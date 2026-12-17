"""Bounded asynchronous Bot API transport. Exceptions never include URLs or bodies."""
import asyncio
import json
import re
import time

import httpx

from archive_media import MediaUnavailable


def document_upload(payload):
    """Достаёт проверяемый .md-документ из задания очереди без передачи пути на диск."""
    import base64
    marker = payload.get("_journal_document") if isinstance(payload, dict) else None
    if not isinstance(marker, dict):
        return None
    filename = marker.get("filename")
    encoded = marker.get("content")
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.md", filename):
        return None
    if not isinstance(encoded, str) or not encoded or len(encoded) > 1_400_000:
        return None
    try:
        raw = base64.b64decode(encoded, validate=True)
    except Exception:
        return None
    if not raw or len(raw) > 1_000_000:
        return None
    return ("document", "md", raw, filename)


class AsyncTelegram:
    def __init__(self, token, error_type, metrics, sends=8, media=2, transport=None):
        self.token, self.error, self.metrics = token, error_type, metrics
        self.rate_lock, self.next_send = asyncio.Lock(), 0.0
        self.control_gate=asyncio.Semaphore(4)
        self.status_gate=asyncio.Semaphore(2)
        self.send_gate, self.media_gate = asyncio.Semaphore(sends), asyncio.Semaphore(media)
        limits = httpx.Limits(max_connections=sends + 2, max_keepalive_connections=sends + 2)
        self.clients = {name: httpx.AsyncClient(
            limits=limits, timeout=httpx.Timeout(connect=5, read=45, write=20, pool=5),
            follow_redirects=False, trust_env=False, transport=transport)
            for name in ('poll','send','files','control','status')}

    async def control_call(self,method,**params):
        if method!='sendMessage':raise ValueError('CONTROL_METHOD_FORBIDDEN')
        async with asyncio.timeout(2.5):
            return await self._call(method,_lane='status',**params)

    async def call(self,method,_upload=None,**params):
        state={'started':False}
        budget=35 if method=='getUpdates' else 8 if method in ('getBusinessConnection','getFile') else 30
        try:
            async with asyncio.timeout(budget):return await self._call(method,_upload,_state=state,**params)
        except TimeoutError:
            error=self.error(503,category='timeout' if state['started'] else 'capacity_timeout');error.method=method;raise error from None
        except self.error as error:
            error.method=method;raise

    async def _call(self, method, _upload=None, _state=None, _lane=None, **params):
        lane='poll' if method=='getUpdates' else 'control' if method=='getBusinessConnection' else 'files' if method=='getFile' else 'send'
        if _lane=='status':lane='status'
        gate = self.status_gate if lane=='status' else self.control_gate if lane=='control' else self.media_gate if lane == 'files' else self.send_gate if lane == 'send' else asyncio.Semaphore(1)
        async with gate:
            if lane in ('send','status'):
                async with self.rate_lock:
                    delay = max(0, self.next_send - time.monotonic())
                    self.next_send = max(self.next_send, time.monotonic()) + .05
                if delay:
                    await asyncio.sleep(delay)
            started = time.monotonic()
            try:
                kwargs = {'json': params}
                if _upload:
                    field, suffix, raw = _upload[:3]
                    suffix = suffix if re.fullmatch(r'[a-zA-Z0-9]{1,10}', suffix) else 'bin'
                    filename = _upload[3] if len(_upload) > 3 else f'journal.{suffix}'
                    if not isinstance(filename, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', filename):
                        filename = f'journal.{suffix}'
                    content_type = ('text/markdown; charset=utf-8' if filename.lower().endswith('.md')
                                    else 'application/octet-stream')
                    kwargs = {'data': {k: v if isinstance(v, str) else json.dumps(v)
                                       for k, v in params.items() if k != field},
                              'files': {field: (filename, raw, content_type)}}
                if _state is not None:_state['started']=True
                response = await self.clients[lane].post(f'https://api.telegram.org/bot{self.token}/{method}', **kwargs)
                result = response.json()
                if not isinstance(result, dict) or type(result.get('ok')) is not bool:
                    raise ValueError()
                if result['ok']:
                    if 'result' not in result:
                        raise ValueError()
                    return result['result']
                code = result.get('error_code', response.status_code)
                retry = (result.get('parameters') or {}).get('retry_after', 5)
                if type(code) is not int or type(retry) is not int or retry < 0:
                    raise ValueError()
                description=result.get('description','')
                description=description.lower() if isinstance(description,str) else ''
                category='api'
                if code==403:
                    category=('bot_blocked' if 'blocked by the user' in description else
                              'private_chat_unavailable' if any(v in description for v in ('user is deactivated','initiate conversation','chat not found')) else 'platform_restricted')
                elif code==400:
                    category=('telegram_size_limit' if method == 'getFile' and 'file is too big' in description else
                              'message_not_modified' if 'message is not modified' in description else
                              'custom_emoji_rejected' if any(token in description for token in ('custom_emoji','custom emoji','premium_account_required','button_icon','button icon')) else
                              'edit_unavailable' if method.startswith('editMessage') and any(v in description for v in ('message to edit not found',"message can't be edited",'message can not be edited')) else
                              'private_chat_unavailable' if 'chat not found' in description else
                              'invalid_attachment' if any(v in description for v in ('file identifier','file_id','file is too big','wrong file')) else 'message_invalid')
                raise self.error(code, retry,category=category)
            except httpx.TimeoutException:
                raise self.error(503, category='timeout') from None
            except httpx.HTTPError:
                raise self.error(503, category='network') from None
            except self.error:
                raise
            except (ValueError, TypeError, AttributeError):
                code = response.status_code if 'response' in locals() and response.status_code >= 500 else 503
                raise self.error(code, category='invalid_response') from None
            except Exception:
                # Custom transports must never leak URL/token/body through an
                # unexpected exception message.
                raise self.error(503, category='network') from None
            finally:
                self.metrics.sample('http_seconds', time.monotonic() - started)

    async def fetch(self,file_id,limit):
        try:
            async with asyncio.timeout(36):return await self._fetch(file_id,limit)
        except TimeoutError:raise self.error(503,category='timeout') from None

    async def _fetch(self, file_id, limit):
        info = await self.call('getFile', file_id=file_id)
        path = info.get('file_path') if isinstance(info, dict) else None
        if not isinstance(path, str) or not all(re.fullmatch(r'[\w.-]+', p, re.ASCII)
                and p not in ('.', '..') for p in path.split('/')):
            raise MediaUnavailable('file_unavailable')
        from archive_media import size_reason
        size = info.get('file_size')
        if isinstance(size, int) and size > limit:
            raise MediaUnavailable(size_reason(size, limit))
        async with self.media_gate:
            try:
                from io import BytesIO
                stream, total = BytesIO(), 0
                async with self.clients['files'].stream('GET', f'https://api.telegram.org/file/bot{self.token}/{path}') as response:
                    if response.status_code != 200:
                        raise self.error(response.status_code)
                    declared = response.headers.get("content-length")
                    if declared and declared.isdecimal() and not response.headers.get("content-encoding"):
                        if len(declared)>19 or int(declared)>limit:
                            raise MediaUnavailable(size_reason(int(declared) if len(declared)<=19 else 2**63, limit))
                        if size is not None and size != int(declared):
                            raise self.error(503,category="incomplete_file")
                        size = int(declared)
                    async for part in response.aiter_bytes(64 * 1024):
                        total += len(part)
                        if total > limit:
                            raise MediaUnavailable(size_reason(total, limit))
                        stream.write(part)
                if not total or isinstance(size, int) and total != size:
                    raise self.error(503, category='incomplete_file')
                return stream.getvalue(), path.rsplit('.', 1)[-1][:10]
            except httpx.TimeoutException:
                raise self.error(503, category='timeout') from None
            except httpx.HTTPError:
                raise self.error(503, category='network') from None

    async def close(self):
        for client in self.clients.values():
            await client.aclose()
