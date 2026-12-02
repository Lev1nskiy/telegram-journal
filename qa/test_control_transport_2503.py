import asyncio
import hashlib
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch
import httpx
import bot_22_experimental as bot
from journal_runtime import Metrics
from journal_transport import AsyncTelegram
from deployment_events import DeploymentInbox


class TransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_status_transport_does_not_wait_for_saturated_normal_senders(self):
        async def response(request):return httpx.Response(200,json={'ok':True,'result':{}})
        api=AsyncTelegram('synthetic',bot.ApiError,Metrics(),sends=1,transport=httpx.MockTransport(response))
        await api.send_gate.acquire()
        try:
            async with asyncio.timeout(.3):await api.control_call('sendMessage',chat_id=11,text='synthetic')
            with self.assertRaises(ValueError):await api.control_call('deleteMessage',chat_id=11)
        finally:api.send_gate.release();await api.close()

    async def test_http_failure_matrix_never_includes_payload_or_token(self):
        for code in (400,401,403,404,409,429,500):
            async def response(request):return httpx.Response(code,json={'ok':False,'error_code':code,'description':'synthetic','parameters':{'retry_after':1}})
            api=AsyncTelegram('TOKEN_SECRET',bot.ApiError,Metrics(),transport=httpx.MockTransport(response))
            try:
                with self.assertRaises(bot.ApiError) as caught:await api.control_call('sendMessage',chat_id=11,text='PRIVATE_PAYLOAD')
                self.assertEqual(caught.exception.code,code)
                self.assertNotIn('TOKEN_SECRET',str(caught.exception));self.assertNotIn('PRIVATE_PAYLOAD',str(caught.exception))
            finally:await api.close()
        for kind in ('timeout','network','invalid_response'):
            async def response(request):
                if kind=='timeout':raise httpx.ReadTimeout('PRIVATE_PAYLOAD')
                if kind=='network':raise httpx.ConnectError('TOKEN_SECRET')
                return httpx.Response(200,content=b'invalid')
            api=AsyncTelegram('TOKEN_SECRET',bot.ApiError,Metrics(),transport=httpx.MockTransport(response))
            try:
                with self.assertRaises(bot.ApiError) as caught:await api.control_call('sendMessage',chat_id=11,text='PRIVATE_PAYLOAD')
                self.assertEqual(caught.exception.category,kind)
            finally:await api.close()

    async def test_old_receipt_waits_without_accepting_events_or_repeated_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'deployment.pub').write_bytes(b'x'*32)
            manager=types.SimpleNamespace(runtime=types.SimpleNamespace(path=root/'journal-99.sqlite3',bot=bot))
            inbox=DeploymentInbox(manager);inbox.directory=root;inbox.public_key=root/'deployment.pub'
            def read(path,maximum=65536):
                return b'x'*32 if path.name=='deployment.pub' else json.dumps({'release_version':'2.5.0.2 RC'}).encode()
            with patch('deployment_events.protected_read',side_effect=read):
                for _ in range(93):await inbox.step()
            self.assertEqual(inbox.status,'WAITING_FOR_CURRENT_RECEIPT')
            # Чтение manifest до появления receipt текущей версии не требуется;
            # старый receipt не может породить ни одного подтверждённого события.
            self.assertFalse(inbox.seen)

    async def test_current_receipt_mismatch_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'deployment.pub').write_bytes(b'x'*32)
            (root/'SHA256SUMS').write_bytes(b'wrong');(root/'release_notes.json').write_bytes(b'wrong')
            manager=types.SimpleNamespace(runtime=types.SimpleNamespace(path=root/'journal-99.sqlite3',bot=bot))
            inbox=DeploymentInbox(manager);inbox.directory=root;inbox.public_key=root/'deployment.pub'
            def read(path,maximum=65536):return b'x'*32 if path.name=='deployment.pub' else json.dumps({'release_version':bot.VERSION,'manifest_sha256':'0'*64}).encode()
            with patch('deployment_events.protected_read',side_effect=read):
                with self.assertRaises(ValueError):await inbox.step()
