# liqi_pb2.py

from pathlib import Path

from google.protobuf import descriptor_pb2
from google.protobuf import descriptor_pool
from google.protobuf import message_factory

pool = descriptor_pool.DescriptorPool()

fds = descriptor_pb2.FileDescriptorSet()

with Path(__file__).with_name("liqi.desc").open("rb") as f:
    fds.ParseFromString(f.read())

pending = list(fds.file)
while pending:
    deferred = []
    for file in pending:
        try:
            pool.Add(file)
        except TypeError:
            deferred.append(file)
    if len(deferred) == len(pending):
        missing = ", ".join(file.name for file in deferred)
        raise RuntimeError(f"Unable to load protobuf descriptor dependencies: {missing}")
    pending = deferred


def _message_class(full_name: str):
    descriptor = pool.FindMessageTypeByName(full_name.lstrip("."))
    get_message_class = getattr(message_factory, "GetMessageClass", None)
    if get_message_class is not None:
        return get_message_class(descriptor)
    return message_factory.MessageFactory(pool).GetPrototype(descriptor)


def message_class(type_name: str):
    """Resolve a descriptor type name such as ``.lq.ResLogin``."""

    return _message_class(type_name)


for file in fds.file:
    for message in file.message_type:
        globals()[message.name] = _message_class(f"{file.package}.{message.name}")
