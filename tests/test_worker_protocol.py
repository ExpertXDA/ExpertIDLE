"""Untrusted framing/schema checks; no subprocess or Qt required."""
import io
import json
import struct
import unittest
import uuid

from expertidle.worker_protocol import (PROTOCOL, ProtocolError, ProtocolLimits,
    decode_message, encode_message, negotiate, read_message, request, response,
    validate_data, validate_message, write_message)


class Fragments(io.BytesIO):
    def read(self, size=-1):return super().read(min(size, 3))


class ShortWriter(io.BytesIO):
    def write(self, data):return super().write(data[:3])


class WorkerProtocolTests(unittest.TestCase):
    def message(self, **changes):
        item = request('test.run', session_id=uuid.uuid4().hex,
                       project_id='fixture-project', document_id=uuid.uuid4().hex,
                       revision=7, run_id=uuid.uuid4().hex,
                       payload={'text': 'Привет 🐟', 'value': 42})
        item.update(changes)
        return item

    def reject(self, code, operation):
        with self.assertRaises(ProtocolError) as caught:operation()
        self.assertEqual(caught.exception.code, code)

    def test_roundtrip_fragmented_control_channel(self):
        message = self.message()
        self.assertEqual(read_message(Fragments(encode_message(message))), message)

    def test_multiple_frames_do_not_merge(self):
        a, b = self.message(), self.message()
        stream = Fragments(encode_message(a) + encode_message(b))
        self.assertEqual(read_message(stream), a)
        self.assertEqual(read_message(stream), b)
        self.assertIsNone(read_message(stream))

    def test_short_writes_finish_the_frame(self):
        stream = ShortWriter();message = self.message()
        write_message(stream, message)
        self.assertEqual(read_message(io.BytesIO(stream.getvalue())), message)

    def test_clean_eof(self):self.assertIsNone(read_message(io.BytesIO()))

    def test_truncated_header(self):
        self.reject('TRUNCATED_FRAME', lambda:read_message(io.BytesIO(b'\0\0')))

    def test_truncated_body(self):
        self.reject('TRUNCATED_FRAME', lambda:read_message(io.BytesIO(struct.pack('!I', 10) + b'{}')))

    def test_oversized_header_rejected_without_reading_body(self):
        stream = io.BytesIO(struct.pack('!I', 2**32 - 1))
        self.reject('TOO_LARGE', lambda:read_message(stream))
        self.assertEqual(stream.tell(), 4)

    def test_empty_frame(self):
        self.reject('TOO_LARGE', lambda:read_message(io.BytesIO(b'\0' * 4)))

    def test_duplicate_keys(self):
        self.reject('DUPLICATE_KEY', lambda:decode_message(b'{"x":1,"x":2}'))

    def test_invalid_utf8(self):
        self.reject('INVALID_JSON', lambda:decode_message(b'{"x":"\xff"}'))

    def test_json_depth_bomb(self):
        self.reject('TOO_DEEP', lambda:decode_message(b'[' * 5000 + b'0' + b']' * 5000))

    def test_json_brackets_and_escapes_inside_strings(self):
        message = self.message(payload={'source': '\\"' + '[' * 200 + ']' * 200})
        self.assertEqual(read_message(io.BytesIO(encode_message(message))), message)

    def test_nonfinite_numbers(self):
        for number in (float('nan'), float('inf'), -float('inf')):
            with self.subTest(number=number):
                self.reject('INVALID_NUMBER', lambda:encode_message(self.message(payload={'value': number})))
        self.reject('INVALID_NUMBER', lambda:decode_message(b'{"x":NaN}'))

    def test_huge_integer(self):
        self.reject('INVALID_NUMBER', lambda:validate_data(2**10000))

    def test_boolean_revision_is_not_an_integer_revision(self):
        self.reject('INVALID_SCHEMA', lambda:validate_message(self.message(revision=True)))

    def test_unknown_or_missing_fields(self):
        message = self.message();message.pop('project_id')
        self.reject('INVALID_SCHEMA', lambda:validate_message(message))
        self.reject('INVALID_SCHEMA', lambda:validate_message(self.message(extra='field')))

    def test_malformed_identifiers_and_kinds(self):
        for field, value in (('request_id', '../path'), ('session_id', []),
                             ('document_id', 'not-a-uuid'), ('kind', 'eval(source)'),
                             ('revision', -1), ('payload', [])):
            with self.subTest(field=field):
                self.reject('INVALID_SCHEMA', lambda:validate_message(self.message(**{field: value})))

    def test_protocol_negotiation(self):
        self.assertEqual(negotiate(['future-version', PROTOCOL]), PROTOCOL)
        self.reject('UNSUPPORTED_PROTOCOL', lambda:negotiate(['old-version']))
        self.reject('UNSUPPORTED_PROTOCOL', lambda:validate_message(self.message(protocol='wrong')))
        self.reject('INVALID_SCHEMA', lambda:negotiate([None]))

    def test_context_echoed_in_every_response(self):
        original = self.message()
        for status in ('started', 'progress', 'partial', 'completed', 'cancelled'):
            result = response(original, status, payload={'count': 1})
            for field in ('request_id', 'run_id', 'session_id', 'document_id', 'revision', 'project_id', 'kind'):
                self.assertEqual(result[field], original[field])
            self.assertNotIn('status', original)

    def test_failure_requires_typed_error(self):
        original = self.message()
        self.reject('INVALID_SCHEMA', lambda:response(original, 'failed'))
        error = {'code': 'TIMEOUT', 'message': 'Worker deadline exceeded.'}
        self.assertEqual(response(original, 'failed', error=error)['error'], error)
        self.reject('INVALID_SCHEMA', lambda:response(original, 'completed', error=error))

    def test_unsupported_objects_never_run_methods(self):
        hits = []
        class Meta(type):
            def __eq__(cls, other):hits.append('eq');return False
        class Trap(metaclass=Meta):
            def __iter__(self):hits.append('iter');raise AssertionError()
            def __repr__(self):hits.append('repr');raise AssertionError()
        self.reject('INVALID_JSON_TYPE', lambda:validate_data({'object': Trap()}))
        self.assertEqual(hits, [])

    def test_cyclic_in_memory_data_rejected(self):
        data = [];data.append(data)
        self.reject('TOO_DEEP', lambda:validate_data(data))

    def test_item_budget_before_queue_allocation(self):
        self.reject('TOO_MANY_ITEMS', lambda:validate_data([None] * 1000, ProtocolLimits(max_nodes=32)))

    def test_large_aggregate_strings(self):
        self.reject('TOO_LARGE', lambda:validate_data(['x' * 200] * 8, ProtocolLimits(max_frame_bytes=512)))

    def test_pickle_and_executable_text_are_not_protocol(self):
        self.reject('INVALID_JSON', lambda:decode_message(b'\x80\x04cos\nsystem\n'))
        self.reject('INVALID_JSON', lambda:decode_message(b'__import__("os").system("bad")'))

    def test_limits_validate_types_and_ranges(self):
        for kwargs in ({'max_frame_bytes': True}, {'max_depth': 100}, {'max_nodes': -1}):
            with self.assertRaises(ValueError):ProtocolLimits(**kwargs)


if __name__ == '__main__':unittest.main()
