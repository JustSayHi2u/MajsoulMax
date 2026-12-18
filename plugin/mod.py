import json
import liqi_new
import random
from collections.abc import Mapping
from pathlib import Path
from ruamel.yaml import YAML
from loguru import logger
from struct import unpack
from proto import liqi_pb2, basic_pb2
from google.protobuf import json_format
from protobuf_compat import message_to_dict


TITLE_CATALOG_PATH = Path('./config/title_catalog.json')
ITEM_CATALOG_PATH = Path('./config/item_catalog.json')



class mod:
    # 这些 RPC 可能引用客户端注入的未拥有角色、皮肤、装扮或物品。
    # 安全预览将它们仅在本地完成，绝不转发给服务器。
    LOCAL_ONLY_REQUESTS = frozenset({
        '.lq.Lobby.changeAvatar',
        '.lq.Lobby.changeCharacterSkin',
        '.lq.Lobby.changeCharacterView',
        '.lq.Lobby.changeCommonView',
        '.lq.Lobby.changeMainCharacter',
        '.lq.Lobby.addFinishedEnding',
        '.lq.Lobby.updateCharacterSort',
        '.lq.Lobby.useTitle',
        '.lq.Lobby.setLoadingImage',
        '.lq.Lobby.saveCommonViews',
        '.lq.Lobby.useCommonView',
        '.lq.Lobby.setHiddenCharacter',
        '.lq.Lobby.receiveCharacterRewards',
        '.lq.Lobby.receiveEndingReward',
        '.lq.Lobby.setRandomCharacter',
        '.lq.Lobby.sendGiftToCharacter',
        '.lq.Lobby.upgradeCharacter',
        '.lq.Lobby.useBagItem',
        '.lq.Lobby.sellItem',
        '.lq.Lobby.openManualItem',
        '.lq.Lobby.openPreChestItem',
        '.lq.Lobby.openRandomRewardItem',
        '.lq.Lobby.openAllRewardItem',
        '.lq.Lobby.composeShard',
        '.lq.Lobby.mmoActivityDebugSetTeamCandidate',
        '.lq.Lobby.mmoActivitySetCharacter',
        '.lq.Lobby.mmoActivitySetTeamMember',
        '.lq.Lobby.majClubActivitySaveRoomData',
        '.lq.Lobby.majClubActivityStartDay',
        '.lq.Lobby.majClubActivityUpgradeCharacterPower',
        '.lq.Lobby.majClubActivityUpgradeCharacterTag',
        '.lq.Lobby.sendActivityGiftToFriend',
        '.lq.Lobby.storyActivityReceiveAllFinishReward',
        '.lq.Lobby.storyActivityReceiveEndingReward',
        '.lq.Lobby.storyActivityReceiveFinishReward',
        '.lq.Lobby.storyActivityUnlock',
        '.lq.Lobby.storyActivityUnlockEnding',
        '.lq.Lobby.storyActivityUnlockEndingAndReceive',
        '.lq.Lobby.unlockActivitySpotEnding',
    })
    OUTBOUND_GUARD_FIELDS = frozenset({
        'avatar',
        'avatar_id',
        'character',
        'character_id',
        'chara_list',
        'charid',
        'ending_id',
        'images',
        'item_id',
        'item_id_list',
        'loading_image',
        'pool',
        'skin',
        'skin_id',
        'story_id',
        'title',
        'view',
        'views',
    })
    PREVIEW_SKIP_NOTIFICATIONS = {
        '.lq.NotifyRoomPlayerUpdate',
        '.lq.NotifyCustomContestSystemMsg',
        '.lq.NotifyAnnouncementUpdate',
    }
    PREVIEW_SKIP_RESPONSES = {
        '.lq.Lobby.createRoom',
        '.lq.Lobby.fetchRoom',
        '.lq.Lobby.fetchAnnouncement',
        '.lq.Lobby.fetchGameRecord',
    }

    def __init__(self,version):
        self.version = version
        self.safe = {}
        self.contract = ''
        self.restore_lobby_account_info = False
        self.yaml = YAML()
        self.max_data = {}
        self.LoadSettings()
        self.AssertOutboundGuards(liqi_new.LiqiProto().rpc_map)
        logger.success('已载入mod')

    def LoadSettings(self):
        self.settings = self.yaml.load('''\
# 需要自定义的配置主要集中在这里，大多数无需修改，在游戏内设置即可更新
config:
  preview_only: true # 安全预览：本地换装可进牌桌，不写服务器/牌谱
  character: 200001  # 当前看板娘
  characters: {}  # 各角色使用的皮肤
  nickname: '' # 旧版昵称字段；安全预览强制留空
  local_display: # 昵称可改登录显示；段位只改已入桌后的本机显示
    nickname: '' # 留空显示真实昵称
    rank_4p: # 四麻段位；id=0 保留真实段位，例如雀豪三星为 10403
      id: 0
      score: 0
    rank_3p: # 三麻段位；id=0 保留真实段位，例如雀豪三星为 20403
      id: 0
      score: 0
  star_chars: [] # 星标角色
  hidden_characters: [] # 隐藏角色（仅保存在本机）
  bianjietishi: false # 强制启用便捷提示，用于部分场没有宝牌指示、和牌指示等
  title: 0  # 当前使用的称号
  loading_image: [] # 加载CG
  emoji: false # 不建议开启，用于解锁角色全部emoji，如果你本身角色没有额外表情，在对局中却发送额外表情，这种行为相当于自爆卡车
  views: # 各装扮页的装扮
    0: []
    1: []
    2: []
    3: []
    4: []
    5: []
    6: []
    7: []
    8: []
    9: []
  views_index: 0 # 正在使用的装扮页
  show_server: false # 显示其他玩家所在服务器
  verified: 0 # 标识设置，0为无标识，1为主播标识，2为Pro标识，显示在名字后面
  anti_replace_nickname: false # 禁止将外服玩家设为默认名称，特殊时期必备
  random_character: # 对局随机角色皮肤
    enabled: false
    pool: []
  safe_mode: false  # 地铁模式，将除自己外所有人变成一姬初始形象，防止被误认为玩黄油。电脑形象请打开“游戏设置-偏好-电脑形象-一姬的初始形象”选项。
''')
        try:
            with open('./config/settings.mod.yaml', 'r', encoding='utf-8') as f:
                temp = YAML()
                localyaml = temp.load(f)
                for i in self.settings.keys():
                    if i in localyaml.keys():
                        for j in self.settings[i]:
                            if j in localyaml[i].keys():
                                self.settings[i][j] = localyaml[i][j]
        except:
            logger.warning(
                '未检测到mod配置文件，已生成默认配置，如需自定义mod配置请手动修改 ./config/settings.mod.yaml')
        self.ApplyPreviewSafety()
        self.load_max_data()
        self.SaveSettings()

    def ApplyPreviewSafety(self):
        config = self.settings['config']
        if not config.get('preview_only', True):
            logger.warning('modern 分支已强制恢复安全预览，拒绝服务器伪写模式')

        config['preview_only'] = True
        config['emoji'] = False
        config['nickname'] = ''
        config['verified'] = 0
        config['bianjietishi'] = False
        config['show_server'] = False
        config['anti_replace_nickname'] = False
        config['safe_mode'] = False
        config['random_character'] = {'enabled': False, 'pool': []}
        self._normalize_local_display(config)
        logger.success('已启用安全预览：牌桌外观仅本地生效，禁止写服务器/牌谱')

    @staticmethod
    def _normalize_local_display(config):
        """校验纯本地身份显示配置，非法值回退为不修改。"""
        display = config.get('local_display')
        if not isinstance(display, Mapping):
            display = {}

        nickname = display.get('nickname', '')
        if not isinstance(nickname, str):
            nickname = ''

        normalized = {'nickname': nickname}
        for key, prefix in (('rank_4p', 1), ('rank_3p', 2)):
            rank = display.get(key)
            if not isinstance(rank, Mapping):
                rank = {}
            rank_id = rank.get('id', 0)
            score = rank.get('score', 0)
            if (
                isinstance(rank_id, bool)
                or not isinstance(rank_id, int)
                or (rank_id != 0 and rank_id // 10000 != prefix)
            ):
                rank_id = 0
            if (
                isinstance(score, bool)
                or not isinstance(score, int)
                or not 0 <= score < 1 << 32
            ):
                score = 0
            normalized[key] = {'id': rank_id, 'score': score}
        config['local_display'] = normalized

    def ApplyLocalDisplay(self, record, *, include_rank=True):
        """只改已收到的本地 protobuf 对象；调用方负责限定为本人。"""
        if not self.preview_only:
            return
        display = self.settings['config']['local_display']
        fields = record.DESCRIPTOR.fields_by_name
        if display['nickname'] and 'nickname' in fields:
            record.nickname = display['nickname']
        if not include_rank:
            return
        for config_key, field_name in (
            ('rank_4p', 'level'),
            ('rank_3p', 'level3'),
        ):
            rank = display[config_key]
            if rank['id'] and field_name in fields:
                level = getattr(record, field_name)
                level.id = rank['id']
                level.score = rank['score']

    def ApplyLocalProfileRankStatistics(self, response):
        """给本人资料页补本地段位索引；服务器原始统计条目保持不变。"""
        if not self.preview_only or not response.HasField('detail_data'):
            return False
        detail = response.detail_data
        if not detail.HasField('rank_statistic'):
            return False

        target_ids = {
            rank['id']
            for rank in self.settings['config']['local_display'].values()
            if isinstance(rank, Mapping) and rank.get('id')
        }
        changed = False
        for rank_data in (
            detail.rank_statistic.total_statistic,
            detail.rank_statistic.month_statistic,
        ):
            existing = {entry.rank_level for entry in rank_data.level_data_list}
            for target_id in sorted(target_ids - existing):
                prefix = target_id // 10000
                source = next(
                    (
                        entry
                        for entry in reversed(rank_data.level_data_list)
                        if entry.rank_level // 10000 == prefix
                    ),
                    None,
                )
                alias = rank_data.level_data_list.add()
                alias.rank_level = target_id
                if source is not None:
                    alias.statistic.CopyFrom(source.statistic)
                else:
                    alias.statistic.CopyFrom(rank_data.all_level_statistic)
                changed = True
        return changed

    @property
    def preview_only(self):
        return bool(self.settings['config'].get('preview_only', True))

    @staticmethod
    def request_identity(message):
        """只读取出站 RPC 的消息 ID 和方法名，不更改 parser 状态。"""
        if not message.from_client or len(message.content) < 4:
            return None
        if message.content[0] != liqi_new.MsgType.Req.value:
            return None
        message_id = unpack('<H', message.content[1:3])[0]
        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(message.content[3:])
        if not envelope.method_name:
            return None
        return message_id, envelope.method_name

    @staticmethod
    def _is_extra_emoji(envelope):
        request = liqi_pb2.ReqBroadcastInGame()
        request.ParseFromString(envelope.data)
        try:
            payload = json.loads(request.content)
            emoji_id = int(payload.get('emo', -1))
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        return emoji_id > 9

    def protected_request_identity(self, message):
        """返回必须在本地失败关闭的出站 RPC，其他消息返回 None。"""
        if not self.preview_only:
            return None
        identity = self.request_identity(message)
        if identity is None:
            return None
        if identity[1] in self.LOCAL_ONLY_REQUESTS:
            return identity
        if identity[1] != '.lq.FastTest.broadcastInGame':
            return None
        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(message.content[3:])
        return identity if self._is_extra_emoji(envelope) else None

    @classmethod
    def _descriptor_has_guarded_field(cls, descriptor, seen=None):
        seen = set() if seen is None else seen
        if descriptor.full_name in seen:
            return False
        seen = seen | {descriptor.full_name}
        for field in descriptor.fields:
            if field.name in cls.OUTBOUND_GUARD_FIELDS:
                return True
            if (
                field.message_type is not None
                and cls._descriptor_has_guarded_field(field.message_type, seen)
            ):
                return True
        return False

    @classmethod
    def AssertOutboundGuards(cls, rpc_map):
        """协议自动更新后，对新增高风险字段采用启动期失败关闭。"""
        unguarded = []
        for method_name, message_types in rpc_map.items():
            request_type = liqi_pb2.message_class(message_types['req'])
            if (
                cls._descriptor_has_guarded_field(request_type.DESCRIPTOR)
                and method_name not in cls.LOCAL_ONLY_REQUESTS
            ):
                unguarded.append(method_name)
        if unguarded:
            raise RuntimeError(
                '新协议含未审计的资产/外观出站 RPC: '
                + ', '.join(sorted(unguarded))
            )

    def SaveSettings(self):
        try:
            with open('./config/settings.mod.yaml', 'w', encoding='utf-8') as f:
                self.yaml.dump(self.settings, f)
        except OSError as error:
            logger.warning('保存 settings.mod.yaml 失败（不影响当前内存生效）：{}', error)

    def load_max_data(self):
        with open('./config/max_data.yaml', 'r', encoding='utf-8') as f:
            yaml = YAML()
            self.max_data = yaml.load(f)
        catalog = json.loads(TITLE_CATALOG_PATH.read_text(encoding='utf-8'))
        allowed_titles = set(catalog.get('title') or [])
        self.max_data['title'] = [
            title_id
            for title_id in self.max_data.get('title', [])
            if title_id in allowed_titles
        ]
        if not self.max_data['title']:
            raise RuntimeError('当前区服可用称号清单为空')
        item_catalog = json.loads(ITEM_CATALOG_PATH.read_text(encoding='utf-8'))
        allowed_items = set(item_catalog.get('item') or [])
        self.max_data['item'] = [
            item_id
            for item_id in self.max_data.get('item', [])
            if item_id in allowed_items
        ]
        if not self.max_data['item']:
            raise RuntimeError('当前区服可用装扮清单为空')
        self._sanitize_local_views(allowed_items)
        configured_title = self.settings['config'].get('title', 0)
        if configured_title and configured_title not in allowed_titles:
            logger.warning(
                '已停用缺少当前区服图片资源的称号：{}；本地称号已回退为无',
                configured_title,
            )
            self.settings['config']['title'] = 0

    def _sanitize_local_views(self, allowed_items):
        """清理旧配置里已经失效或属于其他区服的装扮 ID。"""
        views_by_index = self.settings['config'].get('views')
        if not isinstance(views_by_index, Mapping):
            self.settings['config']['views'] = {index: [] for index in range(10)}
            return

        removed = 0
        for index, views in list(views_by_index.items()):
            if not isinstance(views, list):
                views_by_index[index] = []
                removed += 1
                continue
            sanitized = []
            for view in views:
                if not isinstance(view, Mapping):
                    removed += 1
                    continue
                item_id = view.get('item_id', 0)
                if item_id and item_id not in allowed_items:
                    removed += 1
                    continue
                normalized = dict(view)
                item_id_list = view.get('item_id_list', [])
                if isinstance(item_id_list, list):
                    filtered = [
                        value
                        for value in item_id_list
                        if not value or value in allowed_items
                    ]
                    removed += len(item_id_list) - len(filtered)
                    normalized['item_id_list'] = filtered
                sanitized.append(normalized)
            views_by_index[index] = sanitized
        if removed:
            logger.warning('已从本地装扮页移除 {} 个失效/跨区条目', removed)

    def _default_skin_for_character(self, character_id):
        """优先使用 max_data 下发的官方初始皮肤，再回退旧版编号推导。"""
        init_skins = self.max_data.get('character_init_skin')
        if isinstance(init_skins, Mapping):
            mapped = init_skins.get(character_id)
            if mapped is None:
                mapped = init_skins.get(str(character_id))
            if isinstance(mapped, int) and not isinstance(mapped, bool) and mapped > 0:
                return mapped
        suffix = str(character_id)[4:]
        if suffix.isdigit():
            return int(f'40{suffix}01')
        return 400101

    def _character_skin(self, character_id):
        """安全获取角色当前皮肤，避免配置缺失时触发 KeyError。"""
        characters = self.settings['config'].get('characters')
        if isinstance(characters, Mapping):
            skin = characters.get(character_id)
            if isinstance(skin, int) and not isinstance(skin, bool) and skin > 0:
                return skin
        return self._default_skin_for_character(character_id)

    @staticmethod
    def _resolve_view_item_id(view):
        """解析普通或随机装扮槽位；随机池为空时安全回退而不抛 IndexError。"""
        if not isinstance(view, Mapping):
            return 0
        if view.get('type', 0) == 0:
            item_id = view.get('item_id', 0)
            return item_id if isinstance(item_id, int) and not isinstance(item_id, bool) else 0
        raw_pool = view.get('item_id_list')
        if isinstance(raw_pool, list):
            choices = [
                value
                for value in raw_pool
                if isinstance(value, int) and not isinstance(value, bool) and value > 0
            ]
            if choices:
                return random.choice(choices)
        fallback = view.get('item_id', 0)
        return fallback if isinstance(fallback, int) and not isinstance(fallback, bool) else 0

    def local_response(self, method_name, msg_id, liqi_proto):
        method = liqi_proto.rpc_map.get(method_name)
        if method is None:
            raise KeyError(f'unknown Liqi RPC method: {method_name}')
        response = liqi_pb2.message_class(method['resp'])()
        envelope = basic_pb2.BaseMessage(data=response.SerializeToString())
        return b'\x03' + msg_id.to_bytes(2, 'little') + envelope.SerializeToString()

    def main(self, message, liqi_proto):
        modify = False
        drop = False
        fake = False
        msg = b''
        inject = False
        inject_msg = b''
        from_client = message.from_client
        buf = message.content
        msg_type = liqi_new.MsgType(buf[0])
        msg_block = basic_pb2.BaseMessage()
        if msg_type == liqi_new.MsgType.Notify:
            # Notify没有msg_id
            msg_block.ParseFromString(buf[1:])
            method_name = msg_block.method_name
            if (
                self.settings['config']['preview_only']
                and method_name in self.PREVIEW_SKIP_NOTIFICATIONS
            ):
                return modify, drop, msg, inject, inject_msg
            match method_name:
                case '.lq.NotifyAccountUpdate':
                    data = liqi_pb2.NotifyAccountUpdate()
                    data.ParseFromString(msg_block.data)
                    if data.update.HasField('character'):
                        # 对局结束会下发真实角色的好感度增量。保留通知中的
                        # 金币等奖励，只把角色部分继续表现为本地满好感，避免
                        # 整包丢弃，也避免客户端角色缓存退回服务器状态。
                        modify = True
                        for character in data.update.character.characters:
                            for server_character in self.safe.get('characters', ()):
                                if server_character.charid == character.charid:
                                    server_character.CopyFrom(character)
                                    break
                            character.level = 5
                            character.exp = 0
                            character.is_upgraded = True
                            character.ClearField('rewarded_level')
                            character.rewarded_level.extend([1, 2, 3, 4, 5])
                            skin = self.settings['config']['characters'].get(
                                character.charid
                            )
                            if skin:
                                character.skin = skin
                    if data.update.HasField('main_character'):
                        # 官方会在返回大厅时刷新服务器真实看板娘。只改写发往
                        # 本机的这两个外观字段，通知中的其他奖励照常交给客户端。
                        modify = True
                        character_id = self.settings['config']['character']
                        data.update.main_character.character_id = character_id
                        data.update.main_character.skin_id = self._character_skin(
                            character_id
                        )
                case '.lq.NotifyRoomPlayerUpdate':
                    modify = True
                    data = liqi_pb2.NotifyRoomPlayerUpdate()
                    data.ParseFromString(msg_block.data)
                    for p in data.player_list:
                        if p.account_id == self.safe['account_id']:
                            p.avatar_id = self.settings['config']['characters'][self.settings['config']['character']]
                            if self.settings['config']['nickname'] != '':
                                p.nickname = self.settings['config']['nickname']
                            p.title = self.settings['config']['title']

                        if self.settings['config']['show_server']:
                            p.nickname =self.get_zone_id(p.account_id)+p.nickname
                        if self.settings['config']['safe_mode']:
                            p.character.charid=200001
                            p.character.skin=400101
                            p.avatar_id= 400101
                    # for p in data.update_list:
                    #     if p.account_id == self.safe['account_id']:
                    #         p.avatar_id = self.settings['config']['characters'][self.settings['config']['character']]
                    #         if self.settings['config']['nickname'] != '':
                    #             p.nickname = self.settings['config']['nickname']
                    #         p.title = self.settings['config']['title']
                    #     if self.settings['config']['show_server']:
                    #         p.nickname =self.get_zone_id(p.account_id)+p.nickname
                case '.lq.NotifyGameFinishRewardV2':
                    data = liqi_pb2.NotifyGameFinishRewardV2()
                    data.ParseFromString(msg_block.data)
                    # 客户端离开结算页时会再取一次本人 AccountInfo，并用它
                    # 重建大厅缓存；只允许紧随本局结算的那一次响应恢复本地外观。
                    self.restore_lobby_account_info = True
                    # 终局通知同时承载真实段位、宝箱等奖励和人物好感度。
                    # 只遮蔽发往本机的好感度显示，其他结算字段保持服务器原值。
                    if data.HasField('main_character'):
                        modify = True
                        server_main_character_id = self.safe.get('main_character_id')
                        for c in self.safe.get('characters', ()):
                            if c.charid == server_main_character_id:
                                c.exp = data.main_character.exp
                                c.level = data.main_character.level
                                break
                        data.main_character.add = 0
                        data.main_character.exp = 0
                        data.main_character.level = 5
                case '.lq.NotifyCustomContestSystemMsg':
                    if self.settings['config']['show_server']:
                        modify = True
                        data = liqi_pb2.NotifyCustomContestSystemMsg()
                        data.ParseFromString(msg_block.data)
                        for p in data.game_start.players:
                            p.nickname =self.get_zone_id(p.account_id)+p.nickname
                case '.lq.NotifyAnnouncementUpdate':
                    modify = True
                    data = liqi_pb2.NotifyAnnouncementUpdate()
                    data.ParseFromString(msg_block.data)

        else:
            msg_id = unpack('<H', buf[1:3])[0]
            msg_block.ParseFromString(buf[3:])
            if msg_type == liqi_new.MsgType.Req:
                # Req类型必定是客户端发出的消息
                assert (from_client)
                assert (msg_id < 1 << 16)
                # assert (len(msg_block) == 2)
                assert (msg_id not in liqi_proto.res_type)
                method_name = msg_block.method_name
                # 根据method_name判断是否需要修改
                match method_name:
                    case '.lq.Lobby.changeAvatar':  # 修改对外显示头像，仅本地保存
                        fake = True
                        data = liqi_pb2.ReqChangeAvatar()
                        data.ParseFromString(msg_block.data)
                        for character_id, skin_id in self.settings['config']['characters'].items():
                            if skin_id == data.avatar_id:
                                self.settings['config']['character'] = character_id
                                break
                        self.SaveSettings()
                    case '.lq.Lobby.changeMainCharacter':  # 修改看板娘
                        fake = True
                        data = liqi_pb2.ReqChangeMainCharacter()
                        data.ParseFromString(msg_block.data)
                        self.settings['config']['character'] = data.character_id
                        self.SaveSettings()
                    case '.lq.Lobby.changeCharacterSkin':  # 修改角色皮肤
                        fake = True
                        inject = True
                        data = liqi_pb2.ReqChangeCharacterSkin()
                        data.ParseFromString(msg_block.data)
                        # 保存角色和皮肤
                        self.settings['config']['characters'][data.character_id] = data.skin
                        self.SaveSettings()
                        update_data = liqi_pb2.NotifyAccountUpdate()
                        character = update_data.update.character.characters.add()
                        character.charid = data.character_id
                        character.skin = data.skin
                        character.exp = 0
                        character.is_upgraded = True
                        character.level = 5
                        character.rewarded_level.extend([1, 2, 3, 4, 5])
                        if self.settings['config']['emoji']:
                            character.extra_emoji.extend(
                                self.max_data['emoji'][character.charid])

                        basic = basic_pb2.BaseMessage()
                        basic.method_name = '.lq.NotifyAccountUpdate'
                        basic.data = update_data.SerializeToString()
                        inject_msg = b'\x01' + basic.SerializeToString()
                    case '.lq.Lobby.addFinishedEnding':  # 角色传记
                        fake = True
                    case '.lq.Lobby.updateCharacterSort':  # 角色星标
                        fake = True
                        data = liqi_pb2.ReqUpdateCharacterSort()
                        data.ParseFromString(msg_block.data)
                        # 保存星标角色
                        self.settings['config']['star_chars'] = list(data.sort)
                        self.SaveSettings()
                    case '.lq.Lobby.setHiddenCharacter':  # 隐藏角色
                        fake = True
                        data = liqi_pb2.ReqSetHiddenCharacter()
                        data.ParseFromString(msg_block.data)
                        self.settings['config']['hidden_characters'] = list(data.chara_list)
                        self.SaveSettings()
                    case '.lq.Lobby.useTitle':  # 使用称号
                        fake = True
                        data = liqi_pb2.ReqUseTitle()
                        data.ParseFromString(msg_block.data)
                        if data.title == 0 or data.title in self.max_data['title']:
                            self.settings['config']['title'] = data.title
                            self.SaveSettings()
                        else:
                            logger.warning(
                                '已拒绝缺少当前区服图片资源的称号：{}',
                                data.title,
                            )
                    case '.lq.Lobby.setLoadingImage':  # 加载CG
                        fake = True
                        data = liqi_pb2.ReqSetLoadingImage()
                        data.ParseFromString(msg_block.data)
                        # self.safe['loading_image'] = []
                        self.settings['config']['loading_image'] = list(
                            data.images)
                        self.SaveSettings()
                    case '.lq.Lobby.saveCommonViews':  # 保存装扮
                        fake = True
                        modify = True
                        data = liqi_pb2.ReqSaveCommonViews()
                        data.ParseFromString(msg_block.data)
                        for view in data.views:
                            if view.type == 0 and view.item_id_list != []:
                                view.ClearField('item_id_list')
                            elif view.type == 1 and view.item_id != 0:
                                view.ClearField('item_id')

                        views = message_to_dict(data)
                        self.settings['config']['views'][views['save_index']
                                                         ] = views['views']
                        if views['is_use'] == 1:
                            self.settings['config']['views_index'] = views['save_index']
                        self.SaveSettings()
                    case '.lq.Lobby.useCommonView':  # 修改装扮页
                        fake = True
                        data = liqi_pb2.ReqUseCommonView()
                        data.ParseFromString(msg_block.data)
                        self.settings['config']['views_index'] = data.index
                        self.SaveSettings()
                    case '.lq.Lobby.changeCommonView':  # 旧客户端单槽位装扮
                        fake = True
                        data = liqi_pb2.ReqChangeCommonView()
                        data.ParseFromString(msg_block.data)
                        index = self.settings['config']['views_index']
                        views = [
                            view for view in self.settings['config']['views'][index]
                            if view['slot'] != data.slot
                        ]
                        if data.value:
                            views.append({
                                'slot': data.slot,
                                'item_id': data.value,
                                'type': 0,
                                'item_id_list': [],
                            })
                        self.settings['config']['views'][index] = views
                        self.SaveSettings()
                    case '.lq.Lobby.changeCharacterView':
                        # 该请求会引用本地注入的角色装扮；预览模式下禁止上传。
                        fake = True
                    case '.lq.Lobby.loginBeat':
                        data = liqi_pb2.ReqLoginBeat()
                        data.ParseFromString(msg_block.data)
                        self.contract = data.contract
                    case '.lq.Lobby.readAnnouncement':
                        data = liqi_pb2.ReqReadAnnouncement()
                        data.ParseFromString(msg_block.data)
                        if data.announcement_id == 666666:
                            fake = True
                    case '.lq.Lobby.receiveCharacterRewards':
                        fake = True
                    case '.lq.Lobby.receiveEndingReward':
                        fake = True
                    case '.lq.Lobby.setRandomCharacter':
                        fake = True
                        data = liqi_pb2.ReqRandomCharacter()
                        data.ParseFromString(msg_block.data)
                        self.settings['config']['random_character']['enabled'] = data.enabled
                        self.settings['config']['random_character']['pool'] = message_to_dict(data)['pool']
                        self.SaveSettings()
                    case method if method in self.LOCAL_ONLY_REQUESTS:
                        # 客户端角色/背包包含本地注入项，禁止与服务器资产发生混用。
                        fake = True
                    case '.lq.FastTest.broadcastInGame':
                        if self._is_extra_emoji(msg_block):
                            fake = True
                            logger.warning('已拦截额外对局表情（emo > 9）')
                    case '.lq.Lobby.fetchAccountStatisticInfo':
                        data = liqi_pb2.ReqAccountStatisticInfo()
                        data.ParseFromString(msg_block.data)
                        profile_targets = getattr(
                            liqi_proto, '_majsoulmax_profile_targets', {}
                        )
                        profile_targets[msg_id] = data.account_id
                        liqi_proto._majsoulmax_profile_targets = profile_targets


                if fake:
                    # modern 分支不再保留上游“伪装成 loginBeat 发送”的
                    # 兼容路径；所有本地功能在任何配置下都失败关闭。
                    drop = True
                    modify = False
                    local_messages = [
                        self.local_response(method_name, msg_id, liqi_proto)
                    ]
                    if inject_msg:
                        local_messages.append(inject_msg)
                    inject = True
                    inject_msg = local_messages
                    logger.success('已本地处理，未发送服务器：{}', method_name)
            elif msg_type == liqi_new.MsgType.Res:
                # Res类型必定是客户端收到的消息
                assert (not from_client)
                assert (len(msg_block.method_name) == 0)
                assert (msg_id in liqi_proto.res_type)
                method_name, liqi_pb2_res = liqi_proto.res_type[msg_id]
                if (
                    self.settings['config']['preview_only']
                    and method_name in self.PREVIEW_SKIP_RESPONSES
                ):
                    return modify, drop, msg, inject, inject_msg
                # 根据method_name判断是否需要修改
                match method_name:
                    case '.lq.Lobby.fetchCharacterInfo':  # 获取角色和皮肤信息
                        modify = True
                        data = liqi_pb2.ResCharacterInfo()
                        data.ParseFromString(msg_block.data)
                        self.safe['main_character_id'] = data.main_character_id
                        self.safe['characters'] = data.characters
                        # self.safe['skins'] = data.skins
                        # self.safe['character_sort'] = data.character_sort
                        # START
                        data.ClearField('characters')
                        character_keys = self.settings['config']['characters'].keys(
                        )
                        for c in self.max_data['character']:
                            character = data.characters.add()
                            character.charid = c
                            character.exp = 0
                            character.is_upgraded = True
                            character.level = 5
                            character.rewarded_level.extend([1, 2, 3, 4, 5])
                            if c not in character_keys:
                                self.settings['config']['characters'][c] = (
                                    self._default_skin_for_character(c)
                                )
                            character.skin = self._character_skin(c)
                            if self.settings['config']['emoji']:
                                character.extra_emoji.extend(
                                    self.max_data['emoji'][character.charid])
                        data.ClearField('skins')
                        data.skins.extend(self.max_data['skin'])
                        data.main_character_id = self.settings['config']['character']
                        data.ClearField('character_sort')
                        data.character_sort.extend(
                            self.settings['config']['star_chars'])
                        data.ClearField('hidden_characters')
                        data.hidden_characters.extend(
                            self.settings['config']['hidden_characters'])
                        data.ClearField('finished_endings')
                        data.ClearField('rewarded_endings')
                        data.finished_endings.extend(
                            self.max_data['endings'])
                        data.rewarded_endings.extend(
                            self.max_data['endings'])
                    case '.lq.Lobby.login' | '.lq.Lobby.oauth2Login':  # 登录时

                        modify = True
                        data = liqi_pb2.ResLogin()
                        data.ParseFromString(msg_block.data)
                        self.safe['account_id'] = data.account_id
                        self.safe['nickname'] = data.account.nickname
                        self.safe['skin'] = data.account.avatar_id
                        self.safe['title'] = data.account.title
                        self.safe['loading_image'] = data.account.loading_image
                        # START
                        data.account.avatar_id = self._character_skin(
                            self.settings['config']['character']
                        )
                        for view in self.settings['config']['views'][self.settings['config']['views_index']]:
                            if view.get('slot') == 5:
                                frame_id = self._resolve_view_item_id(view)
                                if frame_id:
                                    data.account.avatar_frame = frame_id
                        if self.settings['config']['nickname'] != '':
                            data.account.nickname = self.settings['config']['nickname']
                        data.account.title = self.settings['config']['title']
                        data.account.ClearField('loading_image')
                        data.account.loading_image.extend(
                            self.settings['config']['loading_image'])
                        data.account.verified = self.settings['config']['verified']
                        # 登录 account.level/level3 也是客户端判断匹配场
                        # 资格的数据源。这里只改昵称，段位必须保留
                        # 服务器真值，否则会出现大厅显示与实际准入不一致。
                        self.ApplyLocalDisplay(data.account, include_rank=False)
                    case '.lq.Lobby.createRoom':  # 友人房 创建房间
                        modify = True
                        data = liqi_pb2.ResCreateRoom()
                        data.ParseFromString(msg_block.data)
                        for p in data.room.persons:
                            p.character.is_upgraded = True
                            p.character.level = 5
                            if p.account_id == self.safe['account_id']:
                                p.avatar_id = self.settings['config']['characters'][self.settings['config']['character']]
                                p.character.charid = self.settings['config']['character']
                                p.character.exp = 0
                                p.character.rewarded_level.extend(
                                    [1, 2, 3, 4, 5])
                                p.character.skin = self.settings['config'][
                                    'characters'][self.settings['config']['character']]
                                if self.settings['config']['emoji']:
                                    p.character.extra_emoji.extend(
                                        self.max_data['emoji'][p.character.charid])
                                if self.settings['config']['nickname'] != '':
                                    p.nickname = self.settings['config']['nickname']
                                p.title = self.settings['config']['title']
                                p.character.ClearField('views')
                                for view in self.settings['config']['views'][self.settings['config']['views_index']]:
                                    view_slot = p.character.views.add()
                                    json_format.ParseDict(view, view_slot)
                                p.verified = self.settings['config']['verified']
                                self.ApplyLocalDisplay(p)
                            if self.settings['config']['show_server']:
                                p.nickname =self.get_zone_id(p.account_id)+p.nickname
                    case '.lq.FastTest.authGame':  # 进入麻将桌
                        modify = True
                        data = liqi_pb2.ResAuthGame()
                        data.ParseFromString(msg_block.data)
                        preview_only = self.settings['config']['preview_only']
                        local_account_id = self.safe.get('account_id')
                        if self.settings['config']['bianjietishi']:
                            data.game_config.mode.detail_rule.bianjietishi = True
                            if data.game_config.meta.mode_id == 15 :
                                data.game_config.meta.mode_id =11
                            elif data.game_config.meta.mode_id == 16:
                                data.game_config.meta.mode_id =12
                            elif data.game_config.meta.mode_id == 25:
                                data.game_config.meta.mode_id =23
                            elif data.game_config.meta.mode_id == 26:
                                data.game_config.meta.mode_id =24

                        for p in data.players:
                            # 安全预览只改客户端收到的本人外观。
                            # 其他玩家、出牌、结算和服务器状态保持原样。
                            if not preview_only or p.account_id == local_account_id:
                                p.character.level = 5
                                p.character.is_upgraded = True
                                p.character.ClearField('rewarded_level')
                                p.character.rewarded_level.extend([1, 2, 3, 4, 5])
                                p.character.exp = 0
                            if p.account_id == local_account_id:
                                if self.settings['config']['random_character']['enabled'] and self.settings['config']['random_character']['pool']!=[]: # 处理随机角色
                                    item = random.choice(self.settings['config']['random_character']['pool'])
                                    p.character.charid = item['character_id']
                                    p.avatar_id = p.character.skin = item['skin_id']
                                else:
                                    p.character.charid = self.settings['config']['character']
                                    p.avatar_id = p.character.skin = self._character_skin(
                                        self.settings['config']['character']
                                    )
                                if self.settings['config']['emoji']:
                                    p.character.extra_emoji.extend(
                                        self.max_data['emoji'][p.character.charid])
                                if self.settings['config']['nickname'] != '':
                                    p.nickname = self.settings['config']['nickname']
                                p.title = self.settings['config']['title']
                                p.ClearField('views')
                                for view in self.settings['config']['views'][self.settings['config']['views_index']]:
                                    chosen_item_id = self._resolve_view_item_id(view)
                                    if not chosen_item_id:
                                        continue
                                    view_slot = p.views.add()
                                    view_slot.slot = view['slot']
                                    view_slot.item_id = chosen_item_id
                                    if view['slot'] == 5:
                                        p.avatar_frame = chosen_item_id
                                p.verified = self.settings['config']['verified']
                                self.ApplyLocalDisplay(p)

                            if not preview_only and self.settings['config']['show_server']:
                                p.nickname =self.get_zone_id(p.account_id)+p.nickname
                            if not preview_only and self.settings['config']['safe_mode']:
                                p.character.charid=200001
                                p.character.skin=400101
                                p.avatar_id= 400101
                        if not preview_only:
                            for p in data.robots:
                                p.character.level = 5
                                p.character.is_upgraded = True
                                p.character.ClearField('rewarded_level')
                                p.character.rewarded_level.extend([1, 2, 3, 4, 5])
                                p.character.exp = 0
                                if self.settings['config']['safe_mode']:
                                    p.character.charid=200001
                                    p.character.skin=400101
                                    p.avatar_id= 400101
                    case '.lq.Lobby.fetchAccountInfo':  # 个人信息页和游戏结束
                        data = liqi_pb2.ResAccountInfo()
                        data.ParseFromString(msg_block.data)
                        if (
                            self.restore_lobby_account_info
                            and data.account.account_id == self.safe['account_id']
                        ):
                            modify = True
                            self.restore_lobby_account_info = False
                            data.account.avatar_id = self._character_skin(
                                self.settings['config']['character']
                            )
                            for view in self.settings['config']['views'][self.settings['config']['views_index']]:
                                if view.get('slot') == 5:
                                    frame_id = self._resolve_view_item_id(view)
                                    if frame_id:
                                        data.account.avatar_frame = frame_id
                            if self.settings['config']['nickname'] != '':
                                data.account.nickname = self.settings['config']['nickname']
                            data.account.title = self.settings['config']['title']
                            data.account.ClearField('loading_image')
                            data.account.loading_image.extend(
                                self.settings['config']['loading_image'])
                            data.account.verified = self.settings['config']['verified']
                            # 结算后的大厅也会消费这条响应。恢复本地外观和昵称，
                            # 但段位与分数必须保持服务器真值，避免结算前后跳分。
                            self.ApplyLocalDisplay(data.account, include_rank=False)
                        # if self.settings['config']['show_server']:
                        #     match self.get_zone_id(data.account.account_id):
                        #         case 0:
                        #             data.account.nickname = '[C' + b'\xef\xbb\xbf'.decode('utf-8') +'N]'+data.account.nickname
                        #         case 1:
                        #             data.account.nickname = '[JP]'+data.account.nickname
                        #         case 3:
                        #             data.account.nickname = '[EN]'+data.account.nickname
                        #         case _:
                        #             data.account.nickname = '[??]'+data.account.nickname
                    case '.lq.Lobby.fetchAccountStatisticInfo':
                        profile_targets = getattr(
                            liqi_proto, '_majsoulmax_profile_targets', {}
                        )
                        target_account_id = profile_targets.pop(msg_id, None)
                        if target_account_id == self.safe.get('account_id'):
                            data = liqi_pb2.ResAccountStatisticInfo()
                            data.ParseFromString(msg_block.data)
                            modify = self.ApplyLocalProfileRankStatistics(data)
                    case '.lq.Lobby.fetchTitleList':  # 获取称号列表
                        modify = True
                        data = liqi_pb2.ResTitleList()
                        data.ParseFromString(msg_block.data)
                        # self.safe['title_list'] = data.title_list
                        data.ClearField('title_list')
                        data.title_list.extend(self.max_data['title'])
                    case '.lq.Lobby.fetchRoom':  # 获取友人房信息
                        modify = True
                        data = liqi_pb2.ResSelfRoom()
                        data.ParseFromString(msg_block.data)
                        for p in data.room.persons:
                            p.character.is_upgraded = True
                            p.character.level = 5
                            p.character.rewarded_level.extend([1, 2, 3, 4, 5])
                            if p.account_id == self.safe['account_id']:
                                p.avatar_id = self.settings['config']['characters'][self.settings['config']['character']]
                                p.character.charid = self.settings['config']['character']
                                p.character.exp = 0

                                p.character.skin = self.settings['config'][
                                    'characters'][self.settings['config']['character']]
                                if self.settings['config']['emoji']:
                                    p.character.extra_emoji.extend(
                                        self.max_data['emoji'][p.character.charid])
                                if self.settings['config']['nickname'] != '':
                                    p.nickname = self.settings['config']['nickname']
                                p.title = self.settings['config']['title']
                                p.character.ClearField('views')
                                for view in self.settings['config']['views'][self.settings['config']['views_index']]:
                                    view_slot = p.character.views.add()
                                    json_format.ParseDict(view, view_slot)
                                p.verified = self.settings['config']['verified']
                            if self.settings['config']['show_server']:
                                p.nickname =self.get_zone_id(p.account_id)+p.nickname
                    case '.lq.Lobby.fetchBagInfo':  # 获取背包
                        modify = True
                        data = liqi_pb2.ResBagInfo()
                        data.ParseFromString(msg_block.data)
                        self.safe['items'] = data.bag.items
                        data.bag.ClearField('items')
                        # 添加原背包物品
                        for item in self.safe['items']:
                            if item.item_id not in self.max_data['item']:
                                myitem = data.bag.items.add()
                                myitem.item_id = item.item_id
                                myitem.stack = item.stack
                        # 添加其他物品
                        for id in self.max_data['item']:
                            item = data.bag.items.add()
                            item.item_id = id
                            item.stack = 1
                        # 添加加载插图
                        for id in self.max_data['loading_image']:
                            item = data.bag.items.add()
                            item.item_id = id
                            item.stack = 1
                    case '.lq.Lobby.fetchAllCommonViews':  # 获取装扮
                        modify = True
                        data = liqi_pb2.ResAllcommonViews()
                        data.use = self.settings['config']['views_index']
                        for i, view in self.settings['config']['views'].items():
                            views = data.views.add()
                            json_format.ParseDict(
                                {'index': i, 'values': view}, views)
                    case '.lq.Lobby.fetchAnnouncement':
                        modify = True
                        data = liqi_pb2.ResAnnouncement()
                        data.ParseFromString(msg_block.data)
                        MyAnnouncement = liqi_pb2.Announcement()
                        MyAnnouncement.title = '雀魂MAX载入成功'
                        MyAnnouncement.id = 666666
                        MyAnnouncement.header_image = 'internal://2.jpg'
                        MyAnnouncement.content = f'<color=#f9963b>作者：Avenshy        版本：{self.version}</color>\n\
<b>本工具完全免费、开源，如果您为此付费，说明您被骗了！</b>\n\
<b>本工具仅供学习交流，请在下载后24小时内删除，不得用于商业用途，否则后果自负！</b>\n\
<b>本工具有可能导致账号被封禁，给猫粮充钱才是正道！</b>\n\n\
<color=#f9963b>开源地址：</color>\n\
<href=https://github.com/Avenshy/MajsoulMax>https://github.com/Avenshy/MajsoulMax</href>\n\n\
<color=#f9963b>请作者喝咖啡：</color>\n\
<href=https://afdian.net/a/Avenshy>爱发电，支持支付宝、微信</href>\n\
<href=https://patreon.com/Avenshy>Patreon，支持Paypal、信用卡</href>\n\
<color=#f9963b>再次重申：脚本完全免费使用，没有收费功能，请喝咖啡完全自愿，作者非常感谢您！</color>'
                        data.announcements.insert(0, MyAnnouncement)
                    case '.lq.Lobby.fetchInfo':  # 网页版特殊处理
                        modify = True
                        data = liqi_pb2.ResFetchInfo()
                        data.ParseFromString(msg_block.data)

                        # 处理角色和皮肤
                        self.safe['main_character_id'] = data.character_info.main_character_id
                        self.safe['characters'] = data.character_info.characters
                        data.character_info.ClearField('characters')
                        character_keys = self.settings['config']['characters'].keys(
                        )
                        for c in self.max_data['character']:
                            character = data.character_info.characters.add()
                            character.charid = c
                            character.exp = 0
                            character.is_upgraded = True
                            character.level = 5
                            character.rewarded_level.extend([1, 2, 3, 4, 5])
                            if c not in character_keys:
                                self.settings['config']['characters'][c] = (
                                    self._default_skin_for_character(c)
                                )
                            character.skin = self._character_skin(c)
                            if self.settings['config']['emoji']:
                                character.extra_emoji.extend(
                                    self.max_data['emoji'][character.charid])
                        data.character_info.ClearField('skins')
                        data.character_info.skins.extend(
                            self.max_data['skin'])
                        data.character_info.main_character_id = self.settings['config']['character']
                        data.character_info.ClearField('character_sort')
                        data.character_info.character_sort.extend(
                            self.settings['config']['star_chars'])
                        data.character_info.ClearField('hidden_characters')
                        data.character_info.hidden_characters.extend(
                            self.settings['config']['hidden_characters'])
                        data.character_info.ClearField('finished_endings')
                        data.character_info.ClearField('rewarded_endings')
                        data.character_info.finished_endings.extend(
                            self.max_data['endings'])
                        data.character_info.rewarded_endings.extend(
                            self.max_data['endings'])

                        # 处理背包
                        self.safe['items'] = data.bag_info.bag.items
                        data.bag_info.bag.ClearField('items')
                        # 添加原背包物品
                        for item in self.safe['items']:
                            if item.item_id not in self.max_data['item']:
                                myitem = data.bag_info.bag.items.add()
                                myitem.item_id = item.item_id
                                myitem.stack = item.stack
                        # 添加其他物品
                        for id in self.max_data['item']:
                            item = data.bag_info.bag.items.add()
                            item.item_id = id
                            item.stack = 1
                        # 添加加载插图
                        for id in self.max_data['loading_image']:
                            item = data.bag_info.bag.items.add()
                            item.item_id = id
                            item.stack = 1

                        # 处理装扮
                        data.ClearField('all_common_views')
                        data.all_common_views.use = self.settings['config']['views_index']
                        for i, view in self.settings['config']['views'].items():
                            views = data.all_common_views.views.add()
                            json_format.ParseDict(
                                {'index': i, 'values': view}, views)
                        # 处理称号
                        data.ClearField('title_list')
                        data.title_list.title_list.extend(self.max_data['title'])
                        # 处理随机角色皮肤
                        data.ClearField('random_character')
                        json_format.ParseDict(self.settings['config']['random_character'],data.random_character)


                    case '.lq.Lobby.fetchServerSettings':
                        data = liqi_pb2.ResServerSettings()
                        data.ParseFromString(msg_block.data)
                        if self.settings['config']['anti_replace_nickname']:
                            modify = True
                            data.settings.nickname_setting.enable = 0
                            data.settings.nickname_setting.ClearField(
                                'nicknames')
                    case '.lq.Lobby.fetchGameRecord':
                        modify = True
                        data = liqi_pb2.ResGameRecord()
                        data.ParseFromString(msg_block.data)
                        uuid = data.head.uuid
                        result = '发现读入牌谱！\n'
                        for account in data.head.accounts:
                            match account.seat:
                                case 0:
                                    result+='東: '
                                case 1:
                                    result+='南: '
                                case 2:
                                    result+='西: '
                                case 3:
                                    result+='北: '
                            account.character.level = 5
                            account.character.is_upgraded = True
                            account.character.rewarded_level.extend([1, 2, 3, 4, 5])
                            account.character.exp = 0
                            if account.account_id == self.safe['account_id']:
                                result+='（自己）'
                                if self.settings['config']['random_character']['enabled'] and self.settings['config']['random_character']['pool']!=[]: # 处理随机角色
                                    item = random.choice(self.settings['config']['random_character']['pool'])
                                    account.character.charid = item['character_id']
                                    account.avatar_id = account.character.skin = item['skin_id']
                                else:
                                    account.character.charid = self.settings['config']['character']
                                    account.avatar_id = account.character.skin = self._character_skin(
                                        self.settings['config']['character']
                                    )

                                if self.settings['config']['emoji']:
                                    account.character.extra_emoji.extend(
                                        self.max_data['emoji'][account.character.charid])
                                if self.settings['config']['nickname'] != '':
                                    account.nickname = self.settings['config']['nickname']
                                account.title = self.settings['config']['title']
                                account.ClearField('views')
                                for view in self.settings['config']['views'][self.settings['config']['views_index']]:
                                    chosen_item_id = self._resolve_view_item_id(view)
                                    if not chosen_item_id:
                                        continue
                                    view_slot = account.views.add()
                                    view_slot.slot = view['slot']
                                    view_slot.item_id = chosen_item_id
                                    if view['slot'] == 5:
                                        account.avatar_frame = chosen_item_id
                                account.verified = self.settings['config']['verified']
                            elif self.settings['config']['safe_mode']:
                                account.character.charid=200001
                                account.character.skin=400101
                                account.avatar_id= 400101
                            if self.settings['config']['show_server']:
                                account.nickname =self.get_zone_id(account.account_id)+account.nickname

                            result += f'{self.get_zone_id(account.account_id)}{account.nickname}\n\
账号id: {account.account_id}   加好友id: {self.encode_account_id2(account.account_id)}\n\
主视角牌谱链接: {uuid}_a{self.encode_account_id(account.account_id)}\n\
主视角牌谱链接（匿名）: {self.encodePaipuUUID(uuid)}_a{self.encode_account_id(account.account_id)}_2\n\n'

                        result+='注意：只有在同一服务器才能添加好友！'
                        logger.success(result)

                    case '.lq.Lobby.fetchRandomCharacter':
                        modify = True
                        data = liqi_pb2.ResRandomCharacter()
                        json_format.ParseDict(self.settings['config']['random_character'],data)


            else:
                logger.error(f'unknown msgtype: {msg_type}')
        if modify:
            msg_block.data = data.SerializeToString()
            if msg_type == liqi_new.MsgType.Notify:
                msg = b'\x01' + msg_block.SerializeToString()
            else:
                msg = buf[:3] + msg_block.SerializeToString()
            self.SaveSettings()

        return modify, drop, msg, inject, inject_msg

    def get_zone_id(self, id:int):
        i = id >> 23
        if 0 <= i <= 6:
            return '[C' + b'\xef\xbb\xbf'.decode('utf-8') + 'N]'
        elif 7 <= i <= 12:
            return '[JP]'
        elif 13 <= i <= 15:
            return '[EN]'
        else:
            return '[??]'
    def encodePaipuUUID(self,uuid) :
        result = ''
        code0=ord('0')
        codeA=ord('a')
        for i,char in enumerate(uuid):
            code = ord(char)
            temp = -1
            if code >= code0 and code0+ 10 > code :
                temp = code - code0
            elif code >= codeA and codeA + 26 > code:
                temp= code - codeA + 10
            if -1 != temp:
                temp = (temp + 17 + i) % 36
                if 10 > temp:
                    result += chr(temp + code0)
                else:
                    result +=  chr(temp + codeA - 10)

            else:
                result += char
        return result
    def encode_account_id(self,id:int) :
            return int((7 * id + 1117113 ^ 86216345) + 1358437)

    def encode_account_id2(self,p:int):
        p = 6139246 ^ p
        H = 67108863
        S = p & ~H
        Z = p & H
        for i in range(5):
            Z = (511 & Z) << 17 | Z >> 9
        return int(Z + S + 1e7)

if __name__ == '__main__':
    mod.mod()
