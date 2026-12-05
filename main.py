#coding=utf-8
from telethon import TelegramClient, events, sync, errors, Button
from telethon.tl.functions.messages import EditMessageRequest
from telethon.tl.functions.bots import SetBotCommandsRequest
from telethon.tl.types import BotCommand, BotCommandScopeDefault
from html import escape as html_escape
import socks,os,datetime
import re as regex
import diskcache
import time
from urllib.parse import urlparse
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest
from telethon.tl.functions.messages import CheckChatInviteRequest
from telethon.tl.functions.channels import DeleteHistoryRequest
from telethon.tl.functions.channels import LeaveChannelRequest, DeleteChannelRequest
from logger import logger
from config import config,_current_path as current_path
from telethon import utils as telethon_utils
from telethon.tl.types import PeerChannel
from telethon.extensions import markdown,html
from asyncstdlib.functools import lru_cache as async_lru_cache
import asyncio
from utils.common import is_allow_access,banner,is_msg_block,get_event_chat_username,get_event_chat_username_list,build_sublist_msg
from utils import db_model as utils
from utils.quick import split_keywords, default_channels, is_regex_keyword


# 配置访问tg服务器的代理
proxy = None
if all(config['proxy'].values()): # 同时不为None
  logger.info(f'proxy info:{config["proxy"]}')
  proxy = (getattr(socks,config['proxy']['type']), config['proxy']['address'], config['proxy']['port'])
# proxy = (socks.SOCKS5, '127.0.0.1', 1088)

account = config['account']
account['bot_name'] = account.get('bot_name') or account['bot_username']
tmp_path = f'{current_path}/.tmp/'
cache = diskcache.Cache(tmp_path)# 设置缓存文件目录  当前tmp文件夹。用于缓存分步执行命令的操作，避免bot无法找到当前输入操作的进度
client = TelegramClient(f'{tmp_path}/.{account["username"]}_tg_login', account['api_id'], account['api_hash'], proxy = proxy)
client.start(phone=account['phone'])
# client.start()

# 设置bot，且直接启动
bot = TelegramClient(f'{tmp_path}/.{account["bot_name"]}', account['api_id'], account['api_hash'],proxy = proxy).start(bot_token=account['bot_token'])

def js_to_py_re(rx):
  '''
  解析js的正则字符串到python中使用
  只支持ig两个匹配模式
  '''
  query, params = rx[1:].rsplit('/', 1)
  if 'g' in params:
      obj = regex.findall
  else:
      obj = regex.search

  # May need to make flags= smarter, but just an example...    
  return lambda L: obj(query, L, flags=regex.I if 'i' in params else 0)

def is_regex_str(string):
  """
    正则表达式严格校验
    :param rule: 输入规则字符串
    :return: True 如果为合法正则语法
  """
  # return regex.search(r'^/.*/[a-zA-Z]*?$',string)
  if not string.startswith('/'): # "PS4/PS5" is a plain keyword
    return False
  try:
      query, params = string[1:].rsplit('/', 1)
      if query:
        regex.compile(query)  # 编译正则表达式
        return True
  except:
      return False
  
  return False

def is_regex_str_fuzzy(rule):
  return is_regex_str(rule)
  # match = regex.fullmatch(r"^/(.+)/([a-zA-Z]*)$", rule)
  # return bool(match)

@async_lru_cache(maxsize=None)
async def client_get_entity(entity,_):
  '''
  读取频道信息
  client.get_entity 内存缓存替代方法
  
  尽量避免get_entity出现频繁请求报错 
  A wait of 19964 seconds is required (caused by ResolveUsernameRequest)

  Args:
      entity (_type_): 同get_entity()参数
      _ (_type_): lru缓存标记值
  
  Example:
    缓存 1天
    await client_get_entity(real_id, time.time() // 86400 )

    缓存 10秒
    await client_get_entity(real_id, time.time() // 10 )

  Returns:
      Entity: 
  '''
  return await client.get_entity(entity)



async def cache_set(*args):
  '''
  缓存写入 异步方式

  wiki：https://github.com/grantjenks/python-diskcache/commit/dfad0aa27362354901d90457e465b8b246570c3e

  Returns:
      _type_: _description_
  '''
  loop = asyncio.get_running_loop()
  future = loop.run_in_executor(None, cache.set, *args)
  result = await future
  return result

async def cache_get(*args):
  loop = asyncio.get_running_loop()
  future = loop.run_in_executor(None, cache.get, *args)
  result = await future
  return result
  
async def resolve_invit_hash(invit_hash,expired_secends = 60 * 5):
  '''
  解析邀请链接  https://t.me/+G-w4Ovfzp9U4YTFl
  默认缓存5min

  Args:
      invite_hash (str): e.g. G-w4Ovfzp9U4YTFl
      expired_secends (int): None: not cache , 60:  1min

  Returns:
      Tuple | None: (marked_id,chat_title)
  '''
  if not invit_hash: return None
  marked_id = ''
  chat_title = ''

  cache_key = f'01211resolve_invit_hash{invit_hash}'
  find = await cache_get(cache_key)
  if find: 
    logger.info(f'resolve_invit_hash HIT CACHE: {invit_hash}')
    return find
    
  logger.info(f'resolve_invit_hash MISS: {invit_hash}')
  chatinvite = await client(CheckChatInviteRequest(invit_hash))
  if chatinvite and hasattr(chatinvite,'chat'):# 已加入
    # chatinvite.chat.id # 1695903641
    # chatinvite.chat.title # '测试'

    marked_id  = telethon_utils.get_peer_id(PeerChannel(chatinvite.chat.id)) # 转换为marked_id 
    chat_title = chatinvite.chat.title
    channel_entity = chatinvite.chat
    rel = (marked_id,chat_title,channel_entity)
    await cache_set(cache_key,rel,expired_secends)
    # cache.set(cache_key,rel,expired_secends)
    return rel
  return None

# client相关操作 目的：读取消息
@client.on(events.MessageEdited)
@client.on(events.NewMessage())
async def on_greeting(event):
    '''Greets someone'''
    # telethon.events.newmessage.NewMessage.Event
    # telethon.events.messageedited.MessageEdited.Event
    if not event.chat: # 私有群组出现None
      channel_entity = await client_get_entity(event.chat_id,None)
      if channel_entity:
        event_chat = channel_entity
        setattr(event_chat,'username','')
      else:
        logger.error(f'event_chat empty. event: { event }')
        raise events.StopPropagation
    else:
      event_chat = event.chat
    
    if not hasattr(event_chat,'username'):
      logger.error(f'event_chat not found username:{event_chat}')
      raise events.StopPropagation

    if event_chat.username == account['bot_name']: # 不监听当前机器人消息
      logger.debug(f'不监听当前机器人消息, event_chat.username: { event_chat.username }')
      raise events.StopPropagation

    # 是否拒绝来自其它机器人发在群里的消息
    if 'block_bot_msg' in config and config['block_bot_msg']:
      if hasattr(event.message.sender,'bot') and event.message.sender.bot :
        logger.debug(f'不监听所有机器人消息, event_chat.username: { event_chat.username }')
        raise events.StopPropagation
        
    # if not event.is_group:# channel 类型
    if True:# 所有消息类型，支持群组
      message = event.message

      text = message.text
      if message.file and message.file.name:
        # text += ' file:{}'.format(message.file.name)# 追加上文件名
        text += ' {}'.format(message.file.name)# 追加上文件名

      # 打印消息
      _title = ''
      if not hasattr(event_chat,'title'):
        logger.warning(f'event_chat not found title:{event_chat}')
      else:
        _title = f'event.chat.title:{event_chat.title},'
      logger.debug(f'event.chat.username: {get_event_chat_username(event_chat)},event.chat.id:{event_chat.id},{_title} event.message.id:{event.message.id},text:{text}')

      # 1.方法(失败)：转发消息 
      # chat = 'keyword_alert_bot' #能转发 但是不能真对特定用户。只能转发给当前允许账户的bot
      # from_chat = 'tianfutong'
      # chat = 349506543# 无法使用chat_id直接转发 没有任何反应
      # chat = 1354871670
      # await message.forward_to('keyword_alert_bot')
      # await client.forward_messages(chat, message)
      # await bot.forward_messages(chat, message)
      # await client.forward_messages(chat, message.id, from_chat)

      # 2.方法：直接发送新消息,非转发.但是可以url预览达到效果

      # 查找当前频道的所有订阅
      event_chat_username_list = get_event_chat_username_list(event_chat)
      event_chat_username = get_event_chat_username(event_chat)
      placeholders = ','.join('?' for _ in event_chat_username_list)# 占位符填充

      condition_strs = ['l.chat_id = ?']
      if event_chat_username_list:
        condition_strs.append(f' l.channel_name in ({placeholders}) ')

      sql = f"""
      select u.chat_id,l.keywords,l.id,l.chat_id
from user_subscribe_list as l  
INNER JOIN user as u on u.id = l.user_id 
where ({' OR '.join(condition_strs)}) and l.status = 0  order by l.create_time  desc
      """
      
      # bind = [str(event.chat_id)]
      bind = [str(telethon_utils.get_peer_id(PeerChannel(event.chat_id)))] # 确保查询和入库的id单位统一 marked_id 
      if event_chat_username_list:
        bind += event_chat_username_list
        
      find = utils.db.connect.execute_sql(sql,tuple(bind)).fetchall()
      if find:
        logger.info(f'channel: {event_chat_username_list}; all chat_id & keywords:{find}') # 打印当前频道，订阅的用户以及关键字

        for receiver,keywords,l_id,l_chat_id in find:
          try:
            # 消息发送去重规则
            MSG_UNIQUE_RULE_MAP = {
              'SUBSCRIBE_ID': f'{receiver}_{l_id}',
              'MESSAGE_ID': f'{receiver}_{message.id}',
            }
            if 'msg_unique_rule' not in config:
              config['msg_unique_rule'] = 'SUBSCRIBE_ID'
            assert config['msg_unique_rule'] in MSG_UNIQUE_RULE_MAP,'config "msg_unique_rule" error!!!'
            CACHE_KEY_UNIQUE_SEND = MSG_UNIQUE_RULE_MAP[config['msg_unique_rule']]
            logger.debug(f'msg_unique_rule:{config["msg_unique_rule"]} --> {CACHE_KEY_UNIQUE_SEND}')

            # 优先返回可预览url
            channel_url = f'https://t.me/{event_chat_username}/' if event_chat_username else get_channel_url(event_chat_username,event.chat_id)

            channel_msg_url= f'{channel_url}{message.id}'
            send_cache_key = f'_LAST_{l_id}_{message.id}_send'
            if isinstance(event,events.MessageEdited.Event):# 编辑事件
              # 24小时内新建2秒后的编辑不提醒
              if cache.get(send_cache_key) and (event.message.edit_date - event.message.date) > datetime.timedelta(seconds=2): 
                logger.error(f'{channel_msg_url} repeat send. deny!')
                continue
            if not l_chat_id:# 未记录频道id
              logger.info(f'update user_subscribe_list.chat_id:{event.chat_id}  where id = {l_id} ')
              re_update = utils.db.user_subscribe_list.update(chat_id = str(event.chat_id) ).where(utils.User_subscribe_list.id == l_id)
              re_update.execute()
            
            chat_title = event_chat_username or event.chat.title
            if is_regex_str_fuzzy(keywords):# 输入为正则字符串
              regex_match = js_to_py_re(keywords)(text)# 进行正则匹配 只支持ig两个flag
              if isinstance(regex_match,regex.Match):#search()结果
                regex_match = [regex_match.group()]
              regex_match_str = []# 显示内容
              for _ in regex_match:
                item = ''.join(_) if isinstance(_,tuple) else _
                if item:
                  regex_match_str.append(item) # 合并处理掉空格
              regex_match_str = list(set(regex_match_str))# 处理重复元素
              if regex_match_str:# 默认 findall()结果
                # # {chat_title} \n\n
                channel_title = f"\n\nCHANNEL: {chat_title}" if not event_chat_username else ""

                message_str = f'[#FOUND]({channel_msg_url}) **{regex_match_str}**{channel_title}'
                if cache.add(CACHE_KEY_UNIQUE_SEND,1,expire=5):
                  logger.info(f'REGEX: receiver chat_id:{receiver}, l_id:{l_id}, message_str:{message_str}')
                  if isinstance(event,events.NewMessage.Event):# 新建事件
                    cache.set(send_cache_key,1,expire=86400) # 发送标记缓存一天
                  
                  # 黑名单检查
                  if is_msg_block(receiver=receiver,msg=message.text,channel_name=event_chat_username,channel_id=event.chat_id):
                    continue
                  
                  await bot.send_message(receiver, message_str,link_preview = True,parse_mode = 'markdown',buttons = alert_buttons(l_id,keywords))
                else:
                  # 已发送该消息
                  logger.debug(f'REGEX send repeat. rule_name:{config["msg_unique_rule"]}  {CACHE_KEY_UNIQUE_SEND}:{channel_msg_url}')
                  continue

              else:
                logger.debug(f'regex_match empty. regex:{keywords} ,message: t.me/{event_chat_username}/{event.message.id}')
            else:#普通模式
              if keywords.lower() in text.lower():
                # # {chat_title} \n\n
                channel_title = f"\n\nCHANNEL: {chat_title}" if not event_chat_username else ""
                message_str = f'[#FOUND]({channel_msg_url}) **{keywords}**{channel_title}'
                if cache.add(CACHE_KEY_UNIQUE_SEND,1,expire=5):
                  logger.info(f'TEXT: receiver chat_id:{receiver}, l_id:{l_id}, message_str:{message_str}')
                  if isinstance(event,events.NewMessage.Event):# 新建事件
                    cache.set(send_cache_key,1,expire=86400) # 发送标记缓存一天

                  # 黑名单检查
                  if is_msg_block(receiver=receiver,msg=message.text,channel_name=event_chat_username,channel_id=event.chat_id):
                    continue

                  await bot.send_message(receiver, message_str,link_preview = True,parse_mode = 'markdown',buttons = alert_buttons(l_id,keywords))
                else:
                  # 已发送该消息
                  logger.debug(f'TEXT send repeat. rule_name:{config["msg_unique_rule"]}  {CACHE_KEY_UNIQUE_SEND}:{channel_msg_url}')
                  continue
          except errors.rpcerrorlist.UserIsBlockedError  as _e:
            # User is blocked (caused by SendMessageRequest)  用户已手动停止bot
            logger.error(f'{_e}')
            pass # 关闭全部订阅
          except ValueError  as _e:
            # 用户从未使用bot
            logger.error(f'{_e}')
            # 删除用户订阅和id
            isdel = utils.db.user.delete().where(utils.User.chat_id == receiver).execute()
            user_id = utils.db.user.get_or_none(chat_id=receiver)
            if user_id:
              isdel2 = utils.db.user_subscribe_list.delete().where(utils.User_subscribe_list.user_id == user_id.id).execute()
          except AssertionError as _e:
            raise _e
          except Exception as _e:
            logger.error(f'{_e}')
      else:
        logger.debug(f'sql find empty. event.chat.username:{event_chat_username}, find:{find}, sql:{sql}')

        if 'auto_leave_channel' in config and config['auto_leave_channel']:
          if event_chat_username:# 公开频道/组
            logger.info(f'Leave  Channel/group: {event_chat_username}')
            await leave_channel(event_chat_username)


# bot相关操作
def parse_url(url):
  """
  解析url信息 
  根据urllib.parse操作 避免它将分号设置为参数的分割符以出现params的问题
  Args:
      url ([type]): [string]
  
  Returns:
      [dict]: [按照个人认为的字段区域名称]  <scheme>://<host>/<uri>?<query>#<fragment>
  """
  if regex.search(r'^t\.me/',url):
    url = f'http://{url}'

  res = urlparse(url) # <scheme>://<netloc>/<path>;<params>?<query>#<fragment>
  result = {}
  result['scheme'],result['host'],result['uri'],result['_params'],result['query'],result['fragment'] = list(res)
  if result['_params'] or ';?' in url:
    result['uri'] += ';'+result['_params']
    del result['_params']
  return result

def get_channel_url(event_chat_username,event_chat__id):
  """
  获取频道/群组 url
  优先返回chat_id的url

  https://docs.telethon.dev/en/latest/concepts/chats-vs-channels.html#converting-ids

  Args:
      event_chat_username (str): 频道名地址 e.g. tianfutong 
      event_chat__id (str): 频道的非官方id。 e.g. -1001630956637
  """
  # event.is_private 无法判断
  # 判断私有频道
  # is_private = True if not event_chat_username else False
  host = 'https://t.me/'
  url = ''
  if event_chat__id:
    real_id, peer_type = telethon_utils.resolve_id(int(event_chat__id)) # 转换为官方真实id
    url = f'{host}c/{real_id}/'
  elif event_chat_username:
    url = f'{host}{event_chat_username}/'
  return url


def parse_full_command(command, keywords, channels):
  """
  处理多字段的命令参数  拼接合并返回
    Args:
        command ([type]): [命令 如 subscribe  unsubscribe]
        keywords ([type]): [description]
        channels ([type]): [description]

    Returns:
        [type]: [description]
  """
  keywords_list = keywords.split(',')
  if is_regex_str(keywords):# 正则字符串
    keywords_list = [keywords]

  channels_list = channels.split(',')
  res = {}
  for keyword in keywords_list:
    keyword = keyword.strip()
    for channel in channels_list:
      channel = channel.strip()
      uri = parse_url(channel)['uri']
      channel = uri.strip('/')
      channel = regex.sub('^joinchat/(.+)',r'+\1',channel)
      find_channel = regex.search(r'^c/(\d+)|^(\+.+)',channel)
      if find_channel:
        for i in find_channel.groups():
          if i:
            channel = i
            break
      res[f'{channel}{keyword}'] = (keyword,channel)# 去重
  return list(res.values())

async def join_channel_insert_subscribe(user_id,keyword_channel_list):
  """
  加入频道 且 写入订阅数据表

  支持传入频道id

  Raises:
      events.StopPropagation: [description]
  """
  res = []
  # 加入频道
  for k,c in keyword_channel_list:
    username = ''
    chat_id = ''
    try:
      is_chat_invite_link = False
      if c.lstrip('-').isdigit():# 整数
        real_id, peer_type = telethon_utils.resolve_id(int(c))
        channel_entity = None
        # 不请求channel_entity
        # channel_entity = await client_get_entity(real_id, time.time() // 86400 )
        chat_id = telethon_utils.get_peer_id(PeerChannel(real_id)) # 转换为marked_id 
      else:# 传入普通名称
        if regex.search(r'^\+',c):# 邀请链接
          is_chat_invite_link = True
          c = c.lstrip('+')
          channel_entity = None
          chat_id = ''
          chatinvite =  await resolve_invit_hash(c)
          if chatinvite:
            chat_id,chat_title,channel_entity = chatinvite
        else:
          channel_entity = await client_get_entity(c, time.time() // 86400) 
          chat_id = telethon_utils.get_peer_id(PeerChannel(channel_entity.id)) # 转换为marked_id 
      
      if channel_entity: 
        username = get_event_chat_username(channel_entity) or ''
      
      if channel_entity and not channel_entity.left: # 已加入该频道
        logger.warning(f'user_id：{user_id}触发检查  已加入该私有频道:{chat_id}  invite_hash:{c}')
        res.append((k,username,chat_id))
      else:
        if is_chat_invite_link:
          # 通过邀请链接加入私有频道
          logger.info(f'user_id：{user_id}通过邀请链接加入私有频道{c}')
          await client(ImportChatInviteRequest(c))
          chatinvite =  await resolve_invit_hash(c)
          if chatinvite:
            chat_id,chat_title,channel_entity = chatinvite
            res.append((k,username,chat_id))
        else:
          await client(JoinChannelRequest(channel_entity or chat_id))
          res.append((k,username,chat_id))
        
    except errors.InviteHashExpiredError as _e:
      logger.error(f'{c} InviteHashExpiredError ERROR:{_e}')
      return f'Cannot use invite link: {c}\nLink has expired.'
    except errors.UserAlreadyParticipantError as _e:# 重复加入私有频道
      logger.warning(f'{c} UserAlreadyParticipantError ERROR:{_e}')
      return f'Cannot use invite link: already a participant'
    except Exception as _e: # 不存在的频道
      logger.error(f'{c} JoinChannelRequest ERROR:{_e}')
      
      # 查询本地记录是否存在
      channel_name_or_chat_id = regex.sub(r'^(?:http[s]?://)?t.me/(?:c/)?','',c) # 清洗多余信息
      find = utils.db.connect.execute_sql('select 1 from user_subscribe_list where status = 0 and (channel_name = ? or chat_id = ?)' ,(channel_name_or_chat_id,channel_name_or_chat_id)).fetchall()
      logger.warning(f'{c} JoinChannelRequest fail. cache join. cache find count: {len(find)}')
      if find:
        if len(find) > 1: # 存在1条以上的记录 则直接返回加入成功
          if channel_name_or_chat_id.lstrip('-').isdigit():# 整数
            res.append((k,'',channel_name_or_chat_id))
          else:
            res.append((k,channel_name_or_chat_id,''))
        else:
          return 'Channel error, unable to use: {}\n{}'.format(c,_e)
      else:
        return 'Channel error, unable to use: {}\n{}'.format(c,_e)
    
  # 写入数据表
  result = []
  for keyword,channel_name,_chat_id in res:
    if not channel_name: channel_name = ''
    
    find = utils.db.user_subscribe_list.get_or_none(**{
        'user_id':user_id,
        'keywords':keyword,
        'channel_name':channel_name,
        'chat_id':_chat_id,
      })

    if find:
      re_update = utils.db.user_subscribe_list.update(status = 0 ).where(utils.User_subscribe_list.id == find.id)#更新状态
      re_update = re_update.execute()# 更新成功返回1，不管是否重复执行
      if re_update:
        result.append((find.id,keyword,channel_name,_chat_id))
    else:
      insert_res = utils.db.user_subscribe_list.create(**{
        'user_id':user_id,
        'keywords':keyword,
        'channel_name':channel_name.replace('@',''),
        'create_time':datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'chat_id':_chat_id
      })
      if insert_res:
        result.append((insert_res.id,keyword,channel_name,_chat_id))
  return result

async def leave_channel(channel_name):
  '''
  退出无用的频道/组

  Args:
      channel_name ([type]): [description]
  '''
  try:
      await client(LeaveChannelRequest(channel_name))
      await client(DeleteChannelRequest(channel_name))
      await client(DeleteHistoryRequest(channel_name))
      logger.info(f'退出 {channel_name}')
  except Exception as _e: # 不存在的频道
      return f'Cannot leave channel: {channel_name}, {_e}'
      

def update_subscribe(user_id,keyword_channel_list):
  """
  更新订阅数据表（取消订阅操作）
  """
  # 修改数据表
  result = []
  for keyword,channel_name in keyword_channel_list:
    find = utils.db.user_subscribe_list.get_or_none(**{
      'user_id':user_id,
      'keywords':keyword,
      'channel_name':channel_name,
    })
    if find:
      re_update = utils.db.user_subscribe_list.update(status = 1 ).where(utils.User_subscribe_list.id == find)#更新状态
      re_update = re_update.execute()# 更新成功返回1，不管是否重复执行
      if re_update:
        result.append((keyword,channel_name))
    else:
      result.append((keyword,channel_name))
  return result

# Simplified flow: reply keyboard, plain text = keywords for default chats, inline buttons to manage

BTN_LIST = '📋 Мои слова'
BTN_CHATS = '💬 Чаты'
BTN_HELP = '❓ Помощь'
STATE_ADD_CHAT = 'add_chat'
SEEDED_KEY = 'default_channels_seeded'

HELP_TEXT = '''Пришли слово, и я буду искать его в барахолках.
Несколько слов можно через запятую или каждое с новой строки, фразы с пробелами тоже работают:
<code>xbox, геймпад, беговая дорожка</code>

Регистр не важен. Можно регулярное выражение: <code>/iphone\\s*1[45]/i</code>

📋 Мои слова: список с кнопками удаления.
💬 Чаты: где ищу, там же добавить или убрать барахолку. Можно просто прислать ссылку на чат.
Под каждым найденным объявлением есть кнопка «Не следить».

Чат не из списка для одного слова: <code>/subscribe слово https://t.me/chat</code>'''

ADD_CHAT_PROMPT = '''Пришли ссылку на барахолку:
<code>@baraholka</code>, <code>https://t.me/baraholka</code> или приглашение <code>https://t.me/+AbCdEf</code>

/cancel, чтобы отменить.'''


def main_keyboard():
  return [[Button.text(BTN_LIST, resize=True), Button.text(BTN_CHATS, resize=True), Button.text(BTN_HELP, resize=True)]]


def now_str():
  return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def get_user(chat_id):
  return utils.db.user.get_or_none(chat_id=chat_id)


def ensure_user(chat_id):
  user = get_user(chat_id)
  if not user:
    user = utils.db.user.create(chat_id=chat_id, create_time=now_str())
  return user


def channel_label(channel_name, chat_id):
  if channel_name:
    return f'@{channel_name}'
  if chat_id:
    real_id, _ = telethon_utils.resolve_id(int(chat_id))
    return f'c/{real_id}'
  return '?'


def short(text, limit=24):
  return text if len(text) <= limit else text[:limit - 1] + '…'


def looks_like_chat_link(text):
  return bool(regex.fullmatch(r'@[A-Za-z][\w]{3,}|(?:https?://)?(?:www\.)?t\.me/\S+', text.strip()))


# default chats

async def seed_default_channels():
  '''
  First run after the upgrade: take default_channels from config.yml into the DB once.
  '''
  if cache.get(SEEDED_KEY) or utils.db.default_channel.select().count():
    cache.set(SEEDED_KEY, 1)
    return
  names = default_channels(config)
  saved = 0
  for name in names:
    try:
      entity = await client_get_entity(name, time.time() // 86400)
      save_default_channel(get_event_chat_username(entity) or '', telethon_utils.get_peer_id(entity), getattr(entity, 'title', '') or name)
      saved += 1
    except Exception as _e:
      logger.error(f'seed default channel {name}: {_e}')
  if saved or not names: # retry next time if Telegram did not answer
    cache.set(SEEDED_KEY, 1)


async def get_default_channels():
  await seed_default_channels()
  return list(utils.db.default_channel.select().order_by(utils.Default_channel.id))


def save_default_channel(channel_name, chat_id, title):
  row = utils.db.default_channel.get_or_none(chat_id=str(chat_id))
  if row:
    utils.db.default_channel.update(channel_name=channel_name, title=title).where(utils.Default_channel.id == row.id).execute()
    return utils.db.default_channel.get_by_id(row.id), False
  return utils.db.default_channel.create(channel_name=channel_name, chat_id=str(chat_id), title=title, create_time=now_str()), True


async def join_chat(link):
  '''
  Join a chat by @username, t.me link or invite link with the user account.
  Returns (username, marked_chat_id, title). Raises ValueError with a readable reason.
  '''
  token = parse_full_command('', 'x', link.strip())[0][1]
  if not token:
    raise ValueError('не понял ссылку')
  try:
    if token.startswith('+'):
      invite_hash = token[1:]
      found = await resolve_invit_hash(invite_hash)
      if found:
        _, _, entity = found
      else:
        updates = await client(ImportChatInviteRequest(invite_hash))
        entity = updates.chats[0]
    elif token.lstrip('-').isdigit():
      # t.me/c/<id>/... gives a real id, a pasted -100... id is a marked one
      real_id = telethon_utils.resolve_id(int(token))[0] if token.startswith('-') else int(token)
      entity = await client.get_entity(PeerChannel(real_id))
    else:
      entity = await client.get_entity(token)
      if getattr(entity, 'left', False):
        await client(JoinChannelRequest(entity))
  except errors.InviteHashExpiredError:
    raise ValueError('приглашение устарело')
  except errors.UserAlreadyParticipantError:
    raise ValueError('аккаунт уже в чате, пришли публичную ссылку @name')
  except ValueError as _e:
    raise ValueError(f'чат не найден ({_e})')
  except Exception as _e:
    raise ValueError(str(_e))

  if not hasattr(entity, 'title'):
    raise ValueError('это не группа и не канал')
  return get_event_chat_username(entity) or '', telethon_utils.get_peer_id(entity), entity.title


def upsert_subscription(user_id, keyword, channel_name, chat_id):
  chat_id = str(chat_id)
  same_chat = utils.User_subscribe_list.chat_id == chat_id
  if channel_name:
    same_chat = same_chat | (utils.User_subscribe_list.channel_name == channel_name)
  query = utils.db.user_subscribe_list.select().where(
    utils.User_subscribe_list.user_id == user_id,
    utils.User_subscribe_list.keywords == keyword,
    same_chat,
  ).order_by(utils.User_subscribe_list.status, utils.User_subscribe_list.id)
  row = query.first()
  if row:
    utils.db.user_subscribe_list.update(status=0, chat_id=chat_id, channel_name=channel_name).where(utils.User_subscribe_list.id == row.id).execute()
    return row.id
  return utils.db.user_subscribe_list.create(user_id=user_id, keywords=keyword, channel_name=channel_name, chat_id=chat_id, create_time=now_str()).id


def disable_chat_subscriptions(chat):
  cond = utils.User_subscribe_list.chat_id == chat.chat_id
  if chat.channel_name:
    cond = cond | (utils.User_subscribe_list.channel_name == chat.channel_name)
  return utils.db.user_subscribe_list.update(status=1).where(cond).execute()


async def add_chat(event, link):
  try:
    username, chat_id, title = await join_chat(link)
  except ValueError as _e:
    await event.respond(f'Не получилось добавить: {_e}', parse_mode=None)
    return False

  chat, created = save_default_channel(username, chat_id, title)
  # all words already watched by every user start working in the new chat too
  words = 0
  for user in utils.db.user.select():
    for _, keyword, _ in user_keywords(user.id):
      upsert_subscription(user.id, keyword, username, chat_id)
      words += 1
  text = f'{"Добавил" if created else "Уже в списке"}: {html_escape(title)} ({html_escape(channel_label(username, chat_id))}).'
  if words:
    text += f'\nТвои слова теперь ищутся и там.'
  await event.respond(text, parse_mode='html')
  await send_chats(event)
  return True


async def render_chats():
  chats = await get_default_channels()
  if not chats:
    text = 'Барахолок пока нет. Добавь хотя бы одну, и слова начнут искаться в ней.'
  else:
    lines = '\n'.join(f'• {html_escape(c.title or c.channel_name)} ({html_escape(channel_label(c.channel_name, c.chat_id))})' for c in chats)
    text = f'Слова ищу в этих барахолках:\n{lines}\n\nНажми на чат, чтобы убрать его.'
  buttons = [[Button.inline(f'❌ {short(c.title or c.channel_name, 30)}', data=f'chdel:{c.id}')] for c in chats]
  buttons.append([Button.inline('➕ Добавить барахолку', data='chadd')])
  return text, buttons


async def send_chats(event):
  text, buttons = await render_chats()
  await event.respond(text, parse_mode='html', buttons=buttons, link_preview=False)


# keywords

def user_keywords(user_id):
  '''
  Active subscriptions grouped by keyword: [(any_subscription_id, keyword, [channel labels])]
  '''
  rows = utils.db.connect.execute_sql(
    'select id,keywords,channel_name,chat_id from user_subscribe_list where user_id = ? and status = 0 order by id',
    (user_id,)).fetchall()
  grouped = {}
  for sub_id, keyword, channel_name, chat_id in rows:
    item = grouped.setdefault(keyword, [sub_id, keyword, []])
    label = channel_label(channel_name, chat_id)
    if label not in item[2]:
      item[2].append(label)
  return [tuple(i) for i in grouped.values()]


def keyword_buttons(items, extra=None):
  buttons = []
  row = []
  for sub_id, keyword, _ in items:
    row.append(Button.inline(f'❌ {short(keyword)}', data=f'del:{sub_id}'))
    if len(row) == 2:
      buttons.append(row)
      row = []
  if row:
    buttons.append(row)
  if extra:
    buttons.append(extra)
  return buttons


async def render_list(user):
  items = user_keywords(user.id)
  if not items:
    return 'Пока ничего не отслеживаю. Пришли слово, и я начну искать его в барахолках.', None

  defaults = [channel_label(c.channel_name, c.chat_id) for c in await get_default_channels()]
  lines = []
  for _, keyword, channels in items:
    line = f'• <code>{html_escape(keyword)}</code>'
    if sorted(channels) != sorted(defaults):
      line += f' ({html_escape(", ".join(channels))})'
    lines.append(line)

  head = 'Отслеживаю:'
  if defaults:
    head = f'Отслеживаю в {html_escape(", ".join(defaults))}:'
  text = head + '\n\n' + '\n'.join(lines) + '\n\nНажми на слово, чтобы перестать его искать.'
  return text, keyword_buttons(items, [Button.inline('🗑 Удалить все', data='delall')])


def disable_keyword(user_id, sub_id):
  '''
  Turn off the keyword of subscription sub_id in all chats. Returns the keyword or None.
  '''
  row = utils.db.user_subscribe_list.get_or_none(id=sub_id, user_id=user_id)
  if not row:
    return None
  utils.db.user_subscribe_list.update(status=1).where(
    utils.User_subscribe_list.user_id == user_id,
    utils.User_subscribe_list.keywords == row.keywords,
  ).execute()
  return row.keywords


def alert_buttons(sub_id, keyword):
  return [[Button.inline(f'🔕 Не следить за «{short(keyword)}»', data=f'mute:{sub_id}')]]


async def add_default_keywords(event, user, keywords):
  chats = await get_default_channels()
  if not chats:
    await event.respond('Сначала добавь барахолку, где искать.', buttons=[[Button.inline('➕ Добавить барахолку', data='chadd')]])
    return

  # reuse the spelling of an already watched word: "Xbox" -> existing "xbox"
  existing = {i[1].lower(): i[1] for i in user_keywords(user.id)}
  keywords = list(dict.fromkeys(existing.get(k.lower(), k) for k in keywords))

  for keyword in keywords:
    for chat in chats:
      upsert_subscription(user.id, keyword, chat.channel_name, chat.chat_id)

  added = [i for i in user_keywords(user.id) if i[1] in keywords]
  words = ', '.join(f'<code>{html_escape(k)}</code>' for k in keywords)
  where = html_escape(', '.join(channel_label(c.channel_name, c.chat_id) for c in chats))
  await event.respond(f'Ищу {words} в {where}.', parse_mode='html',
                      buttons=keyword_buttons(added, [Button.inline(BTN_LIST, data='list')]))


@bot.on(events.CallbackQuery)
async def on_button(event):
  chat_id = event.sender_id
  if not is_allow_access(chat_id):
    await event.answer('Это приватный бот.')
    return
  user = get_user(chat_id)
  if not user:
    await event.answer('Нажми /start')
    return

  data = event.data.decode()
  action, _, arg = data.partition(':')

  if action == 'mute':
    keyword = disable_keyword(user.id, int(arg)) if arg.isdigit() else None
    await event.answer(f'Больше не слежу за «{keyword}»' if keyword else 'Уже удалено')
    try:
      # no message and no reply_markup: text stays, inline keyboard is removed
      await bot(EditMessageRequest(peer=await event.get_input_chat(), id=event.message_id))
    except Exception as _e:
      logger.error(f'remove alert buttons: {_e}')
    return

  # chats
  if action in ('chats', 'chadd', 'chdel', 'chdel!'):
    if action == 'chadd':
      cache.set(f'status_{chat_id}', {'current_status': STATE_ADD_CHAT, 'record_value': None}, expire=5 * 60)
      await event.answer()
      await event.respond(ADD_CHAT_PROMPT, parse_mode='html', link_preview=False)
      return
    chat = utils.db.default_channel.get_or_none(id=int(arg)) if arg.isdigit() else None
    if action == 'chdel' and chat:
      await event.edit(f'Убрать {html_escape(chat.title or chat.channel_name)}? Слова перестанут искаться в этом чате.', parse_mode='html', buttons=[[
        Button.inline('Да, убрать', data=f'chdel!:{chat.id}'),
        Button.inline('Нет', data='chats'),
      ]])
      return
    if action == 'chdel!' and chat:
      disable_chat_subscriptions(chat)
      chat.delete_instance()
      await event.answer(f'Убрал {chat.title or chat.channel_name}')
    else:
      await event.answer()
    text, buttons = await render_chats()
    try:
      await event.edit(text, parse_mode='html', buttons=buttons, link_preview=False)
    except errors.MessageNotModifiedError:
      pass
    return

  # keywords
  if action == 'del':
    keyword = disable_keyword(user.id, int(arg)) if arg.isdigit() else None
    await event.answer(f'Удалил «{keyword}»' if keyword else 'Уже удалено')
  elif action == 'delall':
    await event.edit('Удалить все слова?', buttons=[[
      Button.inline('Да, удалить все', data='delall!'),
      Button.inline('Нет', data='list'),
    ]])
    return
  elif action == 'delall!':
    utils.db.user_subscribe_list.update(status=1).where(utils.User_subscribe_list.user_id == user.id).execute()
    await event.answer('Удалил все')
  elif action == 'list':
    await event.answer()
  else:
    await event.answer()
    return

  text, buttons = await render_list(user)
  try:
    await event.edit(text, parse_mode='html', buttons=buttons)
  except errors.MessageNotModifiedError:
    pass


async def send_list(event, user):
  text, buttons = await render_list(user)
  await event.respond(text, parse_mode='html', buttons=buttons)


@bot.on(events.NewMessage(pattern='/start'))
async def start(event):
  """Send a message when the command /start is issued."""
  chat_id = event.message.chat.id

  # 访问授权检查
  if not is_allow_access(chat_id):
    await event.respond(f'Это приватный бот. Твой chat id: `{chat_id}`')
    raise events.StopPropagation

  ensure_user(chat_id)
  await event.respond(HELP_TEXT, parse_mode='html', buttons=main_keyboard())
  raise events.StopPropagation

@bot.on(events.NewMessage(pattern='/subscribe'))
async def subscribe(event):
  """Send a message when the command /subscribe is issued."""
  # insert chat_id
  chat_id = event.message.chat.id
  if not is_allow_access(chat_id):
    await event.respond('Sorry, this is a private bot.')
    raise events.StopPropagation
  
  find = utils.db.user.get_or_none(chat_id=chat_id)
  user_id = find
  if not find:# 不存在用户信息
    await event.respond('Failed. Please input /start')
    raise events.StopPropagation
  
  text = event.message.text
  text = text.replace('，',',')# 替换掉中文逗号
  text = regex.sub(r'\s*,\s*',',',text) # 确保英文逗号间隔中间都没有空格  如 "https://t.me/xiaobaiup, https://t.me/com9ji"
  splitd = [i for i in regex.split(r'\s+',text) if i]# 删除空元素
  if len(splitd) <= 1:
    msg = "Enter keyword to subscribe. Supports JS regex syntax:\n`/[\\s\\S]*/ig`"
    _text, entities = markdown.parse(msg)
    await event.respond(_text,formatting_entities=entities)
    cache.set('status_{}'.format(chat_id),{'current_status':'/subscribe keywords','record_value':text},expire=5*60)#设置5m后过期
  elif len(splitd)  == 3:
    command, keywords, channels = splitd
    result = await join_channel_insert_subscribe(user_id,parse_full_command(command, keywords, channels))
    if isinstance(result,str): 
        logger.error('join_channel_insert_subscribe 错误：'+result)
        await event.respond(result,parse_mode = None) # 提示错误消息
    else:
      msg = ''
      for subscribeid,key,channel,_chat_id in result:
        if _chat_id:
          _chat_id, peer_type = telethon_utils.resolve_id(int(_chat_id))

        if not channel:
          channel = f'<a href="t.me/c/{_chat_id}/-1">{_chat_id}</a>'
        msg += build_sublist_msg(subscribeid,'Keywords',key,channel)

      if msg:
        msg = 'success subscribe:\n\n'+msg 
        text, entities = html.parse(msg)# 解析超大文本 分批次发送 避免输出报错
        for text, entities in telethon_utils.split_text(text, entities):
          await event.respond(text,formatting_entities=entities) 
        #await event.respond('success subscribe:\n'+msg,parse_mode = None)
  raise events.StopPropagation


@bot.on(events.NewMessage(pattern='/unsubscribe_all'))
async def unsubscribe_all(event):
  """Send a message when the command /unsubscribe_all is issued."""
  # insert chat_id
  chat_id = event.message.chat.id
  find = utils.db.user.get_or_none(chat_id=chat_id)
  if not find:# 不存在用户信息
    await event.respond('Failed. Please input /start')
    raise events.StopPropagation
  user_id = find.id
  
  # 查找当前的订阅数据
  _user_subscribe_list = utils.db.connect.execute_sql('select keywords,channel_name,chat_id from user_subscribe_list where user_id = %d and status  = %d' % (user_id,0) ).fetchall()
  if _user_subscribe_list:
    msg = ''
    for keywords,channel_name,chat_id in _user_subscribe_list:
      channel_url = get_channel_url(channel_name,chat_id)
      msg += f'Keyword: {keywords}\nChannel: {channel_url}\n{"---"*12}\n'


    re_update = utils.db.user_subscribe_list.update(status = 1 ).where(utils.User_subscribe_list.user_id == user_id)#更新状态
    re_update = re_update.execute()# 更新成功返回1，不管是否重复执行
    if re_update:
      # await event.respond('success unsubscribe_all:\n' + msg,link_preview = False,parse_mode = None)
      text, entities = html.parse('success unsubscribe_all:\n' + msg)# 解析超大文本 分批次发送 避免输出报错
      for text, entities in telethon_utils.split_text(text, entities):
        await event.respond(text,formatting_entities=entities) 

  else:
    await event.respond('not found unsubscribe list')
  raise events.StopPropagation


@bot.on(events.NewMessage(pattern='/unsubscribe_id'))
async def unsubscribe_id(event):
  '''
  根据id取消订阅
  '''
  chat_id = event.message.chat.id
  find = utils.db.user.get_or_none(chat_id=chat_id)
  user_id = find
  if not find:# 不存在用户信息
    await event.respond('Failed. Please input /start')
    raise events.StopPropagation
  text = event.message.text
  text = text.replace('，',',')# 替换掉中文逗号
  text = regex.sub(r'\s*,\s*',',',text) # 确保英文逗号间隔中间都没有空格  如 "https://t.me/xiaobaiup, https://t.me/com9ji"
  splitd = [i for i in regex.split(r'\s+',text) if i]# 删除空元素
  if len(splitd) > 1:
    ids = [int(i) for i in splitd[1].split(',') if i.isnumeric()]
    if not ids:
      await event.respond('Please input your unsubscribe_id. \ne.g. `/unsubscribe_id 123,321`')
      raise events.StopPropagation
    result = []
    for i in ids:
      re_update = utils.db.user_subscribe_list.update(status = 1 ).where(utils.User_subscribe_list.id == i,utils.User_subscribe_list.user_id == user_id)#更新状态
      re_update = re_update.execute()# 更新成功返回1，不管是否重复执行
      if re_update:
        result.append(i)
    await event.respond('success unsubscribe id:{}'.format(result if result else 'None'))
  elif len(splitd) < 2:
    await event.respond('Enter subscription ID to unsubscribe:')
    cache.set('status_{}'.format(chat_id),{'current_status':'/unsubscribe_id ids','record_value':None},expire=5*60)# 记录输入的关键字
    raise events.StopPropagation
  else:
    await event.respond('not found id')
  raise events.StopPropagation
  

@bot.on(events.NewMessage(pattern='/unsubscribe'))
async def unsubscribe(event):
  """Send a message when the command /unsubscribe is issued."""
  # insert chat_id
  chat_id = event.message.chat.id
  find = utils.db.user.get_or_none(chat_id=chat_id)
  user_id = find
  if not find:# 不存在用户信息
    await event.respond('Failed. Please input /start')
    raise events.StopPropagation
  

  text = event.message.text
  text = text.replace('，',',')# 替换掉中文逗号
  text = regex.sub(r'\s*,\s*',',',text) # 确保英文逗号间隔中间都没有空格  如 "https://t.me/xiaobaiup, https://t.me/com9ji"
  splitd = [i for i in regex.split(r'\s+',text) if i]# 删除空元素
  if len(splitd) <= 1:
    await event.respond('Enter keyword to unsubscribe:')
    cache.set('status_{}'.format(chat_id),{'current_status':'/unsubscribe keywords','record_value':text},expire=5*60)#设置5m后过期
  elif len(splitd)  == 3:
    command, keywords, channels = splitd
    result = update_subscribe(user_id,parse_full_command(command, keywords, channels))
    # msg = ''
    # for key,channel in result:
    #   msg += 'keyword:{}  channel:{}\n'.format(key,channel)
    # if msg:
    #   await event.respond('success unsubscribe:\n'+msg,parse_mode = None)
    await event.respond('success unsubscribe.')

  raise events.StopPropagation


# 限制消息文本长度
@bot.on(events.NewMessage(pattern='/setlengthlimit')) 
async def setlengthlimit(event):
    blacklist_type = 'length_limit'
    command = r'/setlengthlimit'
    # get chat_id
    chat_id = event.message.chat.id
    find = utils.db.user.get_or_none(chat_id=chat_id)
    user_id = find
    if not find:  # 用户信息不存在
        await event.respond('Failed. Please input /start')
        raise events.StopPropagation

    # parse input
    text = event.message.text
    text = text.replace('，', ',')  # 替换掉中文逗号
    text = regex.sub(f'^{command}', '', text).strip()  # 确保英文逗号间隔中间都没有空格
    splitd = [i for i in text.split(',') if i]  # 删除空元素

    find = utils.db.connect.execute_sql('select id,blacklist_value from user_block_list where user_id = ? and blacklist_type=? ' ,(user_id.id,blacklist_type)).fetchone()
    if not splitd:
      if find is None:
        await event.respond(f'lengthlimit not found.')
      else:
        await event.respond(f'setlengthlimit `{find[1]}`')
    else: # 传入多参数 e.g. /setlengthlimit 123
      if len(splitd) == 1 and splitd[0].isdigit():
        blacklist_value = int(splitd[0])

        if find is None:
          # create entry in UserBlockList
          insert_res = utils.db.user_block_list.create(**{
              'user_id': user_id,
              'channel_name': '',
              'chat_id': '',
              'blacklist_type': blacklist_type,
              'blacklist_value': blacklist_value,
              'create_time': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
              'update_time': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
          })

          if insert_res:
              await event.respond(f'Success lengthlimit `{blacklist_value}`')
          else:
              await event.respond(f'Failed lengthlimit `{blacklist_value}`')
        else:
          update_query = utils.db.user_block_list.update(blacklist_value = blacklist_value,update_time=datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')).where(utils.User_block_list.id == find[0])#更新状态
          update_result = update_query.execute()# 更新成功返回1，不管是否重复执行
          if update_result:
            await event.respond(f'Success lengthlimit `{blacklist_value}`')
          else:
            await event.respond(f'Failed lengthlimit `{blacklist_value}`')
    raise events.StopPropagation


@bot.on(events.NewMessage(pattern='/help'))
async def help_command(event):
  await event.respond(HELP_TEXT + '''

Старые команды тоже работают:
/subscribe слово1,слово2 чат1,чат2
/unsubscribe слово чат
/unsubscribe_all
/cancel''', parse_mode='html', buttons=main_keyboard())
  raise events.StopPropagation


# 删除当前记录的用户状态
@bot.on(events.NewMessage(pattern='/cancel'))
async def cancel(event):
  chat_id = event.message.chat.id
  _ = cache.delete('status_{}'.format(chat_id))
  if _ :
    await event.respond('success cancel.')
  raise events.StopPropagation

# 查询当前用户的所有订阅
@bot.on(events.NewMessage(pattern='/list'))
async def _list(event):
  chat_id = event.message.chat.id
  user = get_user(chat_id)
  if not user:
    await event.respond('Нажми /start')
    raise events.StopPropagation
  await send_list(event, user)
  raise events.StopPropagation


# 其余消息的统一处理方法
@bot.on(events.NewMessage)
async def common(event):
  """Echo the user message."""
  chat_id = event.message.chat.id
  text = event.text
  text = text.replace('，',',')# 替换掉中文逗号
  text = regex.sub(r'\s*,\s*',',',text) # 确保英文逗号间隔中间都没有空格  如 "https://t.me/xiaobaiup, https://t.me/com9ji"

  find = cache.get('status_{}'.format(chat_id))
  if find and (event.raw_text or '').strip() in (BTN_LIST, BTN_CHATS, BTN_HELP):
    cache.delete('status_{}'.format(chat_id))
    find = None
  if find:

    # 执行订阅
    if find['current_status'] == '/subscribe keywords':# 当前输入关键字
      await event.respond('Enter channel URL or name to subscribe to:')
      cache.set('status_{}'.format(chat_id),{'current_status':'/subscribe channels','record_value':find['record_value'] + ' ' + text},expire=5*60)# 记录输入的关键字
      raise events.StopPropagation
    elif find['current_status'] == '/subscribe channels':# 当前输入频道
      full_command = find['record_value'] + ' ' + text
      splitd = [i for i in regex.split(r'\s+',full_command) if i]# 删除空元素
      if len(splitd)  != 3:
        await event.respond('Keywords must not contain spaces. Use regex instead.')
        raise events.StopPropagation
      command, keywords, channels = splitd
      user_id = utils.db.user.get_or_none(chat_id=chat_id)
      result = await join_channel_insert_subscribe(user_id,parse_full_command(command, keywords, channels))
      if isinstance(result,str): 
        await event.respond(result,parse_mode = None) # 提示错误消息
      else:
        msg = ''
        for subscribeid,key,channel,_chat_id in result:
          if _chat_id:
            _chat_id, peer_type = telethon_utils.resolve_id(int(_chat_id))
          
          if not channel:
            channel = f'<a href="t.me/c/{_chat_id}/-1">{_chat_id}</a>'
          msg += build_sublist_msg(subscribeid,'Keywords',key,channel)

        if msg:
          # await event.respond('success subscribe:\n'+msg,parse_mode = None)
          msg = 'success subscribe:\n\n'+msg 
          text, entities = html.parse(msg)# 解析超大文本 分批次发送 避免输出报错
          for text, entities in telethon_utils.split_text(text, entities):
            await event.respond(text,formatting_entities=entities) 

      cache.delete('status_{}'.format(chat_id))
      raise events.StopPropagation
    
    #取消订阅
    elif find['current_status'] == '/unsubscribe keywords':# 当前输入关键字
      await event.respond('Enter channel URL or name to unsubscribe from:')
      cache.set('status_{}'.format(chat_id),{'current_status':'/unsubscribe channels','record_value':find['record_value'] + ' ' + text},expire=5*60)# 记录输入的关键字
      raise events.StopPropagation
    elif find['current_status'] == '/unsubscribe channels':# 当前输入频道
      full_command = find['record_value'] + ' ' + text
      splitd = [i for i in regex.split(r'\s+',full_command) if i]# 删除空元素
      if len(splitd)  != 3:
        await event.respond('Keywords must not contain spaces. Use regex instead.')
        raise events.StopPropagation
      command, keywords, channels = splitd
      user_id = utils.db.user.get_or_none(chat_id=chat_id)
      result = update_subscribe(user_id,parse_full_command(command, keywords, channels))
      # msg = ''
      # for key,channel in result:
      #   msg += '{},{}\n'.format(key,channel)
      # if msg:
      #   await event.respond('success:\n'+msg,parse_mode = None)
      await event.respond('success unsubscribe..')

      cache.delete('status_{}'.format(chat_id))
      raise events.StopPropagation
    elif find['current_status'] == STATE_ADD_CHAT:
      raw = (event.raw_text or '').strip()
      if await add_chat(event, raw):
        cache.delete('status_{}'.format(chat_id))
      else:
        await event.respond('Пришли другую ссылку или /cancel.')
      raise events.StopPropagation
    elif find['current_status'] == '/unsubscribe_id ids':# 当前输入订阅id
      splitd =  text.strip().split(',')
      user_id = utils.db.user.get_or_none(chat_id=chat_id)
      result = []
      for i in splitd:
        if not i.isdigit():
          continue
        i = int(i)
        re_update = utils.db.user_subscribe_list.update(status = 1 ).where(utils.User_subscribe_list.id == i,utils.User_subscribe_list.user_id == user_id)#更新状态
        re_update = re_update.execute()# 更新成功返回1，不管是否重复执行
        if re_update:
          result.append(i)
      await event.respond('success unsubscribe id:{}'.format(result if result else 'None'))
      cache.delete('status_{}'.format(chat_id))
    raise events.StopPropagation

  # Plain text without a pending command: reply keyboard buttons or keywords to watch
  if not event.is_private or not is_allow_access(chat_id):
    raise events.StopPropagation
  raw = (event.raw_text or '').strip()
  if not raw or (raw.startswith('/') and not is_regex_keyword(raw)):
    raise events.StopPropagation

  user = ensure_user(chat_id)
  if raw == BTN_LIST:
    await send_list(event, user)
  elif raw == BTN_CHATS:
    await send_chats(event)
  elif raw == BTN_HELP:
    await event.respond(HELP_TEXT, parse_mode='html', buttons=main_keyboard())
  elif looks_like_chat_link(raw):
    await add_chat(event, raw)
  else:
    keywords = split_keywords(raw)
    if keywords:
      await add_default_keywords(event, user, keywords)
  raise events.StopPropagation


def set_bot_commands():
  try:
    bot(SetBotCommandsRequest(scope=BotCommandScopeDefault(), lang_code='', commands=[
      BotCommand('list', 'Мои слова'),
      BotCommand('help', 'Как пользоваться'),
      BotCommand('start', 'Показать кнопки'),
    ]))
  except Exception as _e:
    logger.error(f'set bot commands: {_e}')

if __name__ == "__main__":
    set_bot_commands()
    cache.expire()
    print(banner())
    # 开启client loop。防止进程退出
    client.run_until_disconnected()
