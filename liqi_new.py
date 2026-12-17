# 捕获websocket数据并解析雀魂"动作"语义为Json
import json
import base64
from pathlib import Path
from struct import unpack
from enum import Enum
from proto import liqi_pb2, basic_pb2
from protobuf_compat import message_to_dict


class MsgType(Enum):
    Notify = 1
    Req = 2
    Res = 3


_RPC_MAP_CACHE = None


def _load_rpc_map():
    global _RPC_MAP_CACHE
    if _RPC_MAP_CACHE is None:
        rpc_path = Path(__file__).resolve().parent / "proto" / "liqi.json"
        with rpc_path.open("r", encoding="utf-8") as file:
            _RPC_MAP_CACHE = json.load(file)
    return _RPC_MAP_CACHE


class LiqiProto:
    def __init__(self):
        # 解析一局的WS消息队列
        self.tot = 0  # 当前总共解析的包数量
        # (method_name:str,pb.MethodObj) for 256 sliding windows; req->res
        self.res_type = {}  # int -> (method_name,pb2obj)
        self.rpc_map = _load_rpc_map()

    def parse(self, flow_msg):
        # parse一帧WS flow msg，要求按顺序parse
        buf = flow_msg.content
        if not buf:
            raise ValueError("empty websocket message")
        msg_block = basic_pb2.BaseMessage()
        msg_type = MsgType(buf[0])  # 通信报文类型
        if msg_type == MsgType.Notify:
            msg_block.ParseFromString(buf[1:])      # 解析剩余报文结构
            method_name = msg_block.method_name

            _, lq, message_name = method_name.split('.')
            liqi_pb2_notify = liqi_pb2.message_class(f".lq.{message_name}")
            proto_obj = liqi_pb2_notify.FromString(msg_block.data)
            dict_obj = message_to_dict(proto_obj)
            if dict_obj.get('data') and dict_obj.get('name'):
                B = base64.b64decode(dict_obj['data'])
                action_proto_obj = liqi_pb2.message_class(
                    f".lq.{dict_obj['name']}"
                ).FromString(decode(B))
                action_dict_obj = message_to_dict(action_proto_obj)
                dict_obj['data'] = action_dict_obj
            msg_id = self.tot
        else:
            msg_id = unpack('<H', buf[1:3])[0]   # 小端序解析报文编号(0~255)
            msg_block.ParseFromString(buf[3:])
            if msg_type == MsgType.Req:
                assert (msg_id < 1 << 16)
                # assert(len(msg_block) == 2)
                assert (msg_id not in self.res_type)
                method_name = msg_block.method_name
                method = self.rpc_map.get(method_name)
                if method is None:
                    raise KeyError(f"unknown Liqi RPC method: {method_name}")
                req_type = method["req"]
                liqi_pb2_req = liqi_pb2.message_class(req_type)
                proto_obj = liqi_pb2_req.FromString(msg_block.data)
                dict_obj = message_to_dict(proto_obj)
                self.res_type[msg_id] = (
                    method_name,
                    liqi_pb2.message_class(method["resp"]),
                )  # wait response
            elif msg_type == MsgType.Res:
                assert (len(msg_block.method_name) == 0)
                assert (msg_id in self.res_type)
                method_name, liqi_pb2_res = self.res_type.pop(msg_id)
                proto_obj = liqi_pb2_res.FromString(msg_block.data)
                dict_obj = message_to_dict(proto_obj)
        result = {'id': msg_id, 'type': msg_type,
                  'method': method_name, 'data': dict_obj}
        self.tot += 1
        return result


def decode(data: bytes):
    keys = [0x84, 0x5e, 0x4e, 0x42, 0x39, 0xa2, 0x1f, 0x60, 0x1c]
    data = bytearray(data)
    k = len(keys)
    d = len(data)
    for i, j in enumerate(data):
        u = (23 ^ d) + 5 * i + keys[i % k] & 255
        data[i] ^= u
    return bytes(data)
