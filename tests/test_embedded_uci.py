import queue
import threading
import unittest

from educational_arrows.embedded_uci import EmbeddedUCIProcess


class EmbeddedUCITests(unittest.TestCase):
    def test_embedded_engine_handshake_search_and_clean_shutdown(self):
        process = EmbeddedUCIProcess()
        output = queue.Queue()
        observed = []

        def pump():
            for line in process.stdout:
                text = line.rstrip("\r\n")
                observed.append(text)
                output.put(text)
            output.put(None)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()

        def receive_until(predicate, timeout=8.0):
            while True:
                line = output.get(timeout=timeout)
                if line is None:
                    self.fail("UCI output closed before the expected response")
                if predicate(line):
                    return line

        try:
            process.stdin.write("uci\n")
            process.stdin.flush()
            receive_until(lambda line: line == "uciok")

            process.stdin.write("setoption name OwnBook value false\n")
            process.stdin.write("setoption name MultiPV value 2\n")
            process.stdin.write("isready\n")
            process.stdin.flush()
            receive_until(lambda line: line == "readyok")

            process.stdin.write("position startpos\n")
            process.stdin.write("go depth 2 searchmoves e2e4 d2d4\n")
            process.stdin.flush()
            bestmove = receive_until(lambda line: line.startswith("bestmove "))
            self.assertIn(bestmove.split()[1], {"e2e4", "d2d4"})
            self.assertTrue(any(line.startswith("info depth ") for line in observed))
            self.assertTrue(any(" multipv 1 " in line for line in observed))
            self.assertTrue(any(" multipv 2 " in line for line in observed))

            process.stdin.write("quit\n")
            process.stdin.flush()
            self.assertEqual(process.wait(timeout=5.0), 0)
            reader.join(timeout=2.0)
            self.assertFalse(reader.is_alive())
            self.assertEqual(process.poll(), 0)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5.0)
            process.stdin.close()
            process.stdout.close()


if __name__ == "__main__":
    unittest.main()
