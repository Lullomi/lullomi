"""让同步协议解析器在等待连接、响应头或下一段数据时也能检查停止请求。"""

import asyncio
from contextlib import contextmanager

import httpx


@contextmanager
def model_stream(url, headers, body, host, poll=None, before_send=None):
    options = {"headers": headers, "json": body, "extensions": {"sni_hostname": host}}
    settings = {"trust_env": False, "follow_redirects": False, "timeout": 60}
    if poll is None and before_send is None:
        with httpx.Client(**settings) as client, client.stream("POST", url, **options) as resp:
            yield resp
        return

    # 同一协程拥有整个 HTTP 生命周期。ORM 只在事件循环外运行，停止时取消正在等待的 I/O。
    queue = asyncio.Queue(maxsize=32)
    check = object()
    if before_send is not None:
        # 连接就绪后暂停发送，由原 Worker 线程在事件循环外复核数据库授权。
        # 复核异常时 read 直接退出，finally 取消仍在等待的请求。
        approved = asyncio.Event()

        async def trace(name, info):
            if name == "http11.send_request_headers.started":
                approved.clear()
                await queue.put(check)
                await approved.wait()

        options["extensions"]["trace"] = trace

    async def receive():
        async with (
            httpx.AsyncClient(**settings) as client,
            client.stream("POST", url, **options) as response,
        ):
            await queue.put((response.status_code, response.headers))
            async for chunk in response.aiter_raw():
                await queue.put(chunk)

    async def take():
        # 不因心跳而取消正在进行的 HTTP 读取，也不在连接异常时丢掉已收到的分片。
        while queue.empty():
            if reader.done():
                reader.result()
                return None
            try:
                return await asyncio.wait_for(queue.get(), timeout=0.2)
            except TimeoutError:
                return idle
        return queue.get_nowait()

    idle = object()

    def read():
        while True:
            value = runner.run(take())
            if value is check:
                before_send()
                approved.set()
                continue
            if poll is not None:
                poll()
            if value is not idle:
                return value

    class Fragments(httpx.SyncByteStream):
        def __iter__(self):
            while (chunk := read()) is not None:
                yield chunk

    with asyncio.Runner() as runner:
        reader = runner.get_loop().create_task(receive())
        try:
            status, response_headers = read()
            yield httpx.Response(status, headers=response_headers, stream=Fragments())
        finally:
            reader.cancel()
            # 先退出流和连接池再释放 Worker 槽位。保留调用方原始异常。
            runner.get_loop().run_until_complete(asyncio.gather(reader, return_exceptions=True))
