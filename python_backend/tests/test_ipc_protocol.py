from python_backend.common.ipc_protocol import decode_message, encode_message


def test_encode_decode_round_trip() -> None:
    payload = {"id": "1", "cmd": "health.ping", "payload": {"x": 1}}
    encoded = encode_message(payload)
    decoded = decode_message(encoded)
    assert decoded == payload


def test_decode_rejects_invalid_json() -> None:
    try:
        decode_message(b"not-json\n")
    except Exception as err:
        assert "JSON" in str(err)
    else:
        raise AssertionError("Expected decode failure")
