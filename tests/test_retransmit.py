# tests/test_retransmit.py
# A request without answer is sent again, with the same Message ID and token (a class A device loses frames and
# deduplicates on the Message ID); `stop` sends the Observe deregistration. Real aiocoap client against a UDP socket of ::1 that drops the first copies.
#
#     .venv/bin/python tests/test_retransmit.py
import asyncio
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import aiocoap
import cbor2 as cbor

from cli import CockpitCLI


class LossyDevice(asyncio.DatagramProtocol):
    """Records the datagrams; answers from the copy number `answer_from` on with a NON 2.05 (never if 0)."""

    def __init__(self, answer_from):
        self.answer_from = answer_from
        self.received = []
        self.peer = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        self.received.append(data)
        self.peer = addr
        if self.answer_from and len(self.received) >= self.answer_from:
            self.send(data, cbor.dumps("answer"))

    def send(self, request, payload, observe=None):
        """A NON 2.05 with the token of `request`, an Observe option if asked."""
        tkl = request[0] & 0x0F
        token = request[4:4 + tkl]
        options = b"" if observe is None else bytes([0x61, observe])      # option 6, one byte
        self.transport.sendto(bytes([0x50 | tkl, 0x45, 0x70, len(self.received) + (observe or 0)]) + token
                              + options + b"\xff" + payload, self.peer)


class Retransmission(unittest.IsolatedAsyncioTestCase):
    async def start(self, answer_from, **options):
        loop = asyncio.get_running_loop()
        self.transport, device = await loop.create_datagram_endpoint(lambda: LossyDevice(answer_from),
                                                                     local_addr=("::1", 0))
        with redirect_stdout(io.StringIO()):
            cli = CockpitCLI("[::1]", self.transport.get_extra_info("sockname")[1], [], **options)
        cli.protocol = await aiocoap.Context.create_client_context()
        self.addAsyncCleanup(cli.protocol.shutdown)
        self.addCleanup(self.transport.close)
        return cli, device

    async def test_the_same_message_is_sent_again(self):
        cli, device = await self.start(3, timeout=5, retransmit=0.2, retries=2)
        with redirect_stdout(io.StringIO()) as out:
            payload = await cli._fetch([1])
        self.assertEqual(cbor.loads(payload), "answer")
        self.assertEqual(len(device.received), 3)
        self.assertEqual(len(set(device.received)), 1)          # same Message ID, token and options
        self.assertIn("sending the request again (2/2)", out.getvalue())

    async def test_an_answered_request_is_not_sent_again(self):
        cli, device = await self.start(1, timeout=5, retransmit=0.2, retries=2)
        await cli._fetch([1])
        await asyncio.sleep(0.5)
        self.assertEqual(len(device.received), 1)

    async def test_the_answer_is_given_up(self):
        cli, device = await self.start(0, timeout=1, retransmit=0.2, retries=2)
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(asyncio.TimeoutError, "no answer after 1 s"):
            await cli._fetch([1])
        self.assertEqual(len(device.received), 3)               # the first and two copies, not more

    async def test_no_retry(self):
        cli, device = await self.start(0, timeout=0.6, retransmit=0.1, retries=0)
        with self.assertRaises(asyncio.TimeoutError):
            await cli._fetch([1])
        self.assertEqual(len(device.received), 1)

    async def test_an_observation_registered_by_a_copy_notifies(self):
        cli, device = await self.start(0, timeout=5, retransmit=0.2, retries=2)
        request = cli._coap_request("s", cbor.dumps([1]))
        request.opt.observe = 0
        observation = cli.protocol.request(request, handle_blockwise=False)

        async def device_side():
            while len(device.received) < 2:
                await asyncio.sleep(0.02)
            device.send(device.received[-1], cbor.dumps("registered"), observe=1)
            await asyncio.sleep(0.2)
            device.send(device.received[-1], cbor.dumps("notified"), observe=2)

        task = asyncio.ensure_future(device_side())
        with redirect_stdout(io.StringIO()):
            first = await cli._response(observation, request)
        self.assertEqual(cbor.loads(first.payload), "registered")
        async for notification in observation.observation:
            self.assertEqual(cbor.loads(notification.payload), "notified")
            break
        await task
        self.assertEqual(len(set(device.received)), 1)

    async def observe(self, cli, device):
        """An observation registered and followed by a task, as `follow 1` does."""
        request = cli._coap_request("s", cbor.dumps([60001, 1]))
        request.opt.observe = 0
        observation = cli.protocol.request(request, handle_blockwise=False)
        cli._registrations[("follow", 1)] = request

        async def listen():
            await cli._response(observation, request)
            try:
                async for _ in observation.observation:
                    pass
            finally:
                observation.observation.cancel()
                observation._stop_interest()

        cli._follow_tasks[1] = asyncio.ensure_future(listen())
        while not device.received:
            await asyncio.sleep(0.02)
        device.send(device.received[0], cbor.dumps("registered"), observe=1)
        await asyncio.sleep(0.1)
        return request

    async def stop(self, cli, device, answers):
        """`stop 1`, the device answering each copy with the Observe option of `answers` (None: removed)."""
        with redirect_stdout(io.StringIO()) as out:
            await cli.cmd_stop(1)
            for n, observe in enumerate(answers, start=2):
                while len(device.received) < n:
                    await asyncio.sleep(0.02)
                device.send(device.received[-1], cbor.dumps("x"), observe=observe)
            await asyncio.wait_for(cli._stopping[("follow", 1)], 2)
        return out.getvalue()

    async def test_stop_tells_the_device(self):
        cli, device = await self.start(0, timeout=5, retransmit=2, retries=2)
        registration = await self.observe(cli, device)
        out = await self.stop(cli, device, [None])
        self.assertIn("the device stopped the follow", out)
        first, removal = (aiocoap.Message.decode(d) for d in device.received)
        self.assertEqual(removal.token, registration.token)     # RFC 7641, 3.6
        self.assertNotEqual(removal.mid, first.mid)
        self.assertEqual((first.opt.observe, removal.opt.observe), (0, 1))
        self.assertEqual((removal.code, removal.opt.uri_path, removal.payload),
                         (aiocoap.FETCH, ("s",), first.payload))
        self.assertEqual(cli._registrations, {})

    async def test_a_late_notification_is_not_the_answer_to_the_removal(self):
        cli, device = await self.start(0, timeout=5, retransmit=2, retries=2)
        await self.observe(cli, device)
        out = await self.stop(cli, device, [2, None])
        self.assertIn("the device stopped the follow", out)
        self.assertEqual(len(device.received), 3)

    async def test_other_requests_get_their_own_token(self):
        cli, device = await self.start(0, timeout=5, retransmit=2, retries=2)
        registration = await self.observe(cli, device)
        await self.stop(cli, device, [None])
        device.answer_from = 1
        await cli._fetch([1])
        self.assertNotEqual(aiocoap.Message.decode(device.received[-1]).token, registration.token)


if __name__ == "__main__":
    unittest.main(verbosity=2)
