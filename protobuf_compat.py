"""Compatibility helpers for supported protobuf runtimes."""

from google.protobuf.json_format import MessageToDict


def message_to_dict(message):
    """Return protobuf JSON with proto field names and scalar defaults.

    protobuf 5 renamed ``including_default_value_fields`` to
    ``always_print_fields_with_no_presence``. Supporting both keeps the addon
    usable with old standalone builds while allowing current Python/mitmproxy.
    """

    kwargs = {"preserving_proto_field_name": True}
    try:
        return MessageToDict(
            message,
            always_print_fields_with_no_presence=True,
            **kwargs,
        )
    except TypeError:
        return MessageToDict(
            message,
            including_default_value_fields=True,
            **kwargs,
        )
