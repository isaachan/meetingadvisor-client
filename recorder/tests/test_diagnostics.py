import unittest

from recorder import diagnostics


class DiagnosticsSinkTests(unittest.TestCase):
    def tearDown(self):
        diagnostics.set_sink(None)

    def test_no_sink_is_noop(self):
        self.assertFalse(diagnostics.is_enabled())
        diagnostics.emit('source', 'ignored', value=1)

    def test_sink_receives_structured_event(self):
        rows = []
        diagnostics.set_sink(rows.append)
        self.assertTrue(diagnostics.is_enabled())
        diagnostics.emit('source', 'target', source='loopback', apps=[['b', 'n', 1]])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['category'], 'source')
        self.assertEqual(row['event'], 'target')
        self.assertEqual(row['source'], 'loopback')
        self.assertEqual(row['apps'], [['b', 'n', 1]])
        self.assertIn('wall', row)
        self.assertIn('mono', row)

    def test_reserved_fields_cannot_be_overridden(self):
        rows = []
        diagnostics.set_sink(rows.append)
        diagnostics.emit('mic', 'gate', event='fake', category='fake')
        self.assertEqual(rows[0]['event'], 'gate')
        self.assertEqual(rows[0]['category'], 'mic')

    def test_sink_errors_never_escape(self):
        def broken(_row):
            raise RuntimeError('disk full')

        diagnostics.set_sink(broken)
        diagnostics.emit('uplink', 'connecting')


if __name__ == '__main__':
    unittest.main()
