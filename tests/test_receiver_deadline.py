import asyncio
import unittest

from deadline_delivery import send_receipt
from deadline_drill import exercise


class ReceiverDeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def test_commit_before_and_after_timeout(self):
        before, after = await exercise()
        self.assertEqual([before["stalled_commits_before_retry"], after["stalled_commits_before_retry"]], [0, 1])
        for arm in (before, after):
            self.assertEqual(arm["ordered_unique_receipts"], 32)
            self.assertGreater(arm["peer_commits_during_stall"], 0)

    async def test_partial_ack_cannot_reset_deadline(self):
        done = asyncio.Event()

        async def slow(reader, writer):
            try:
                await reader.readline()
                for part in (b"O", b"K", b"\n"):
                    await asyncio.sleep(0.09)
                    writer.write(part)
                    await writer.drain()
            except ConnectionError:
                pass
            finally:
                writer.close()
                done.set()

        async with await asyncio.start_server(slow, "127.0.0.1", 0) as server:
            with self.assertRaisesRegex(ConnectionError, "deadline"):
                await asyncio.to_thread(send_receipt, server.sockets[0].getsockname()[1], ["synthetic"], 0.2)
            await asyncio.wait_for(done.wait(), 2)
