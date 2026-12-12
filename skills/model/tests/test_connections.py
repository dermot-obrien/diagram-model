# SPDX-License-Identifier: Apache-2.0
"""Connections: a column bound to alternative headers, and the order emit writes columns in.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from model import config, contract, markdown  # noqa: E402

BINDINGS = textwrap.dedent("""\
    bindingsVersion = "1.0"

    [model]
    node_id_attrs = ["abb_id"]
    edge_id_attr  = "iface_id"

    [[markdown.tables]]
    section    = "Building Blocks"
    entity     = "node"
    id_pattern = 'ABB-[0-9]{3}'
    columns    = { id = "Building Block", label = "Building Block" }

    [[markdown.tables]]
    section    = "Connections"
    entity     = "edge"
    id_pattern = 'IF-[0-9]{2}|ABB-[0-9]{3}'
    columns    = { id = "Connection", source = "Provider", target = "Consumer", label = "Purpose" }
    order      = ["id", "target", "source", "label"]

    [[markdown.tables]]
    section    = "Interfaces"
    entity     = "edge"
    id_pattern = 'IF-[0-9]{2}|ABB-[0-9]{3}'
    columns    = { id = "Interface", source = "Provider", target = "Consumer", label = "Purpose" }

    [markdown.scenarios]
    section = "Scenarios"
    columns = { step = "Step", actor = "Actor", action = "Action", edge = "Connection|Interface" }
    """)


def doc(heading, id_col, step_col):
    return textwrap.dedent(f"""\
        # Test

        ## Building Blocks

        | Building Block | Role |
        |---|---|
        | ABB-901 Gateway | Front door |
        | ABB-902 Store | Holds things |

        ## {heading}

        | {id_col} | Consumer | Provider | Purpose |
        |---|---|---|---|
        | IF-01 | ABB-901 Gateway | ABB-902 Store | records |

        ## Scenarios

        ### S1 Fetch

        | Step | Actor | Target | Action | {step_col} |
        |---:|---|---|---|---|
        | 1 | ABB-901 Gateway | ABB-902 Store | asks the store | IF-01 |
        """)


class Connections(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        with open(os.path.join(self.dir, "skill-bindings.toml"), "w", encoding="utf-8") as fh:
            fh.write(BINDINGS)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def read(self, text):
        p = os.path.join(self.dir, "index.md")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        cfg = config.load(None, near=p)
        return p, cfg, markdown.read(p, cfg)

    def test_both_names_read_the_same_model_whatever_the_column_order(self):
        _p, _cfg, new = self.read(doc("Connections", "Connection", "Connection"))
        _p, _cfg, old = self.read(doc("Interfaces", "Interface", "Interface"))
        for m in (new, old):
            self.assertEqual([(e.id, e.source, e.target) for e in m.edges],
                             [("IF-01", "ABB-902", "ABB-901")])
            self.assertEqual(m.scenarios[0].steps[0].edge, "IF-01")

    def test_emit_writes_the_first_name_in_the_bound_order(self):
        _p, cfg, m = self.read(doc("Connections", "Connection", "Connection"))
        out = os.path.join(self.dir, "out.md")
        markdown.write(m, out, cfg)
        with open(out, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("| Connection | Consumer | Provider | Purpose |", text)
        self.assertIn("| IF-01 | ABB-901 | ABB-902 | records |", text)
        self.assertIn("| Step | Actor | Action | Connection |", text)

    def test_the_contract_accepts_either_name_of_an_alternative_column(self):
        for heading, col in (("Connections", "Connection"), ("Interfaces", "Interface")):
            p, cfg, _m = self.read(doc(heading, col, col))
            self.assertEqual([f.rule for f in contract.check(p, cfg)], [], heading)

    def test_an_order_naming_an_unknown_role_is_refused(self):
        bad = BINDINGS.replace('order      = ["id", "target", "source", "label"]',
                               'order      = ["id", "consumer"]')
        with open(os.path.join(self.dir, "skill-bindings.toml"), "w", encoding="utf-8") as fh:
            fh.write(bad)
        with self.assertRaises(SystemExit):
            config.load(None, near=os.path.join(self.dir, "x.md"))


if __name__ == "__main__":
    unittest.main()
