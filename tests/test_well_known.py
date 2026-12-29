# tests/test_well_known.py
# Discovery of the modules with ietf-coreconf-well-known (FETCH of the SID 70001), and the fallback on the DNS.
# No network: the CoAP requests are answered by the test, the DNS lookup is replaced.
#
#     .venv/bin/python tests/test_well_known.py
import asyncio
import io
import os
import sys
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)                      # the default models are given by relative paths

import aiocoap
import cbor2 as cbor
from pycoreconf import CORECONFModel

import cli as cockpit
from cli import CockpitCLI, FetchError, SidCatalog, parse_well_known

WELL_KNOWN = 70001
BOOTSTRAP = 62002

# The list of the draft (draft-toutain-core-restconf-coreconf-gateway): ietf-system 1700 (feature ntp 1710,
# revision 2014-08-06) and coreconf-m2m 62000, with neither. The bytes are the ones of the C firmware test
# (tests/host/test_well_known.c).
DRAFT_LIST = bytes.fromhex("a1" "1a00011171" "82" "a3011906a4" "02811906ae" "034420140806" "a10119f230")

# The list of the station: well-known 70000, coreconf-m2m 62000, bme280 10000200, ietf-schc 2550 (feature
# management 2948), ietf-schc-ccm2m-mgmt 66600
STATION_LIST = bytes.fromhex(
    "1a00011171" "85"
    "a2011a00011170034420261204"
    "a20119f230034420260901"
    "a2011a00989748034420261002"
    "a3011909f60281190b84034420261114"
    "a2011a00010428034420261124")

# /bootstrap as the station sends it: uptime (delta 8), minimal-step (6), inventory (1) of BME280 types (delta 3)
BOOTSTRAP_VALUE = {8: 90, 6: 60, 1: [{3: 10000203}, {3: 10000202}, {3: 10000201}]}


def station_answer(with_bootstrap=True) -> bytes:
    """{70001: [...], 62002: {...}}, the answer of the station to the FETCH of the list of modules."""
    pairs = 2 if with_bootstrap else 1
    out = bytes([0xa0 + pairs]) + STATION_LIST
    if with_bootstrap:
        out += cbor.dumps(BOOTSTRAP) + cbor.dumps(BOOTSTRAP_VALUE)
    return out


class FakeCLI(CockpitCLI):
    """A client that answers its FETCH itself and records them."""

    def __init__(self, answers, sid_files=("coreconf-m2m@2026-12-14.sid", "atmos@2026-08-24.sid"), **kw):
        super().__init__("[::1]", None, list(sid_files), **kw)
        self.answers = answers
        self.fetched = []
        self.dns_lookups = 0
        paths = list(self.sid_files)
        self.sid_paths = list(paths)
        self.catalog = SidCatalog(paths)
        self.model = CORECONFModel(paths)
        self.module = self._structure_module()
        self.catalog.learn = self._no_dns           # the DNS is not reached by the tests

    def _no_dns(self, sid, *a, **kw):
        self.dns_lookups += 1
        return None

    async def _fetch(self, instance_id) -> bytes:
        self.fetched.append(instance_id)
        answer = self.answers.get(instance_id)
        if isinstance(answer, FetchError):
            raise answer
        if answer is None:
            raise AssertionError(f"unexpected FETCH {instance_id}")
        return answer


def run(cli):
    """Run bootstrap() and return what it printed."""
    out = io.StringIO()
    with redirect_stdout(out):
        asyncio.run(cli.bootstrap())
    return out.getvalue()


def not_found(sid):
    return FetchError(sid, aiocoap.NOT_FOUND)


# ---------------------------------------------------------------- the answer of the device

def test_draft_example():
    modules, anticipated = parse_well_known(DRAFT_LIST)
    assert modules == [{"entry_point": 1700, "features": [1710], "revision": "2014-08-06"},
                       {"entry_point": 62000, "features": [], "revision": None}]
    assert anticipated == {}


def test_station_answer_gives_the_modules_and_the_bootstrap():
    modules, anticipated = parse_well_known(station_answer())
    assert [m["entry_point"] for m in modules] == [70000, 62000, 10000200, 2550, 66600]
    assert [m["features"] for m in modules] == [[], [], [], [2948], []]
    assert [m["revision"] for m in modules] == ["2026-12-04", "2026-09-01", "2026-10-02", "2026-11-14",
                                                "2026-11-24"]
    assert anticipated == {BOOTSTRAP: BOOTSTRAP_VALUE}


def test_list_alone():
    modules, anticipated = parse_well_known(station_answer(with_bootstrap=False))
    assert len(modules) == 5
    assert anticipated == {}


def test_a_revision_that_is_not_4_bytes_of_digits_is_ignored():
    payload = cbor.dumps({WELL_KNOWN: [{1: 62000, 3: b"\x20\x26"}, {1: 70000, 3: b"\xff\xff\xff\xff"},
                                       {1: 1700, 3: 20260901}]})
    modules, _ = parse_well_known(payload)
    assert [m["revision"] for m in modules] == [None, None, None]


def test_an_answer_that_is_not_the_list():
    for payload in (cbor.dumps(cbor.undefined),            # a device that does not implement it (draft)
                    cbor.dumps({BOOTSTRAP: {}}),            # another datastore node
                    cbor.dumps({WELL_KNOWN: {"a": 1}}),     # not a list
                    cbor.dumps({WELL_KNOWN: [{3: b" &\t\x01"}]}),   # an entry without entry-point
                    cbor.dumps({WELL_KNOWN: [{1: 62000, 2: 5}]}),   # features that are not a list
                    cbor.dumps([1, 2]), b"\xff"):
        try:
            parse_well_known(payload)
        except Exception:
            continue
        raise AssertionError(f"{payload!r} must not be read as the list of modules")


# ---------------------------------------------------------------- bootstrap()

def test_one_request_gives_the_modules_and_the_bootstrap():
    cli = FakeCLI({WELL_KNOWN: station_answer()})
    text = run(cli)
    assert cli.fetched == [WELL_KNOWN]                      # the bootstrap is not asked for again
    assert cli.dns_lookups == 0                             # every module of the station is a local file
    assert "no second request" in text
    assert cli.module == "coreconf-m2m"
    assert cli.minimal_step == 60
    assert cli._unknown_identity_sids() == []               # bme280 came with the list: its identities are known
    assert len(cli.filters) == 3
    assert "bme280@2026-10-02" in text and "ietf-schc-ccm2m-mgmt@2026-11-24" in text
    assert "ietf-schc@2026-12-14  features: management" in text   # the latest local revision is loaded


def test_the_default_model_has_the_command_of_an_actuator():
    cli = FakeCLI({})
    assert "/coreconf-m2m:transducers/transducer/quantity/command" in cli.model.sids   # `set` writes it, value is config false


def test_the_bootstrap_is_asked_for_when_the_device_does_not_anticipate():
    cli = FakeCLI({WELL_KNOWN: station_answer(with_bootstrap=False),
                   BOOTSTRAP: cbor.dumps({BOOTSTRAP: BOOTSTRAP_VALUE})})
    text = run(cli)
    assert cli.fetched == [WELL_KNOWN, BOOTSTRAP]           # the normal behaviour, once the module name is known
    assert "no second request" not in text
    assert cli.minimal_step == 60
    assert cli._unknown_identity_sids() == []


def test_404_falls_back_on_the_bootstrap_and_the_dns():
    cli = FakeCLI({WELL_KNOWN: not_found(WELL_KNOWN), BOOTSTRAP: cbor.dumps({BOOTSTRAP: BOOTSTRAP_VALUE})})
    learned = []
    cli._learn_from_dns = lambda payload: learned.append(payload)
    text = run(cli)
    assert cli.fetched == [WELL_KNOWN, BOOTSTRAP]
    assert len(learned) == 1                                # the DNS lookup of the old mechanism
    assert "falling back" in text
    assert cli.minimal_step == 60


def test_no_well_known_option_does_not_ask():
    cli = FakeCLI({BOOTSTRAP: cbor.dumps({BOOTSTRAP: BOOTSTRAP_VALUE})}, well_known=False)
    cli._learn_from_dns = lambda payload: None
    text = run(cli)
    assert cli.fetched == [BOOTSTRAP]
    assert "falling back" not in text                       # nothing was tried: nothing to say


def test_an_unreadable_answer_falls_back_too():
    cli = FakeCLI({WELL_KNOWN: cbor.dumps(cbor.undefined), BOOTSTRAP: cbor.dumps({BOOTSTRAP: BOOTSTRAP_VALUE})})
    cli._learn_from_dns = lambda payload: None
    run(cli)
    assert cli.fetched == [WELL_KNOWN, BOOTSTRAP]


def test_another_error_is_not_a_fallback():
    for code in (aiocoap.INTERNAL_SERVER_ERROR, aiocoap.BAD_REQUEST):
        cli = FakeCLI({WELL_KNOWN: FetchError(WELL_KNOWN, code)})
        try:
            run(cli)
        except FetchError as e:
            assert e.code == code
            assert cli.fetched == [WELL_KNOWN]
        else:
            raise AssertionError("a 4.00 or a 5.00 must be reported, not hidden by the fallback")


def test_a_module_found_nowhere_is_looked_up_in_the_dns_and_ignored():
    payload = cbor.dumps({WELL_KNOWN: [{1: 62000}, {1: 77770000}]}) + b""
    cli = FakeCLI({WELL_KNOWN: payload, BOOTSTRAP: cbor.dumps({BOOTSTRAP: BOOTSTRAP_VALUE})})
    text = run(cli)
    assert cli.dns_lookups == 1                             # only the module that is a file nowhere
    assert "77770000  unknown module" in text
    assert cli.fetched == [WELL_KNOWN, BOOTSTRAP]


def test_an_older_sid_file_is_reported():
    payload = cbor.dumps({WELL_KNOWN: [{1: 62000, 3: bytes.fromhex("20270101")}]})
    cli = FakeCLI({WELL_KNOWN: payload, BOOTSTRAP: cbor.dumps({BOOTSTRAP: BOOTSTRAP_VALUE})})
    text = run(cli)
    assert "the device has revision 2027-01-01, the SID file is older" in text


def test_the_newer_revision_of_the_device_is_loaded_when_its_file_is_there():
    payload = cbor.dumps({WELL_KNOWN: [{1: 62000, 3: bytes.fromhex("20261214")}]})
    cli = FakeCLI({WELL_KNOWN: payload, BOOTSTRAP: cbor.dumps({BOOTSTRAP: BOOTSTRAP_VALUE})},
                  sid_files=["coreconf-m2m@2026-09-01.sid", "atmos@2026-08-24.sid"])
    command = "/coreconf-m2m:transducers/transducer/quantity/command"    # came with the revision 2026-12-14
    assert command not in cli.model.sids
    text = run(cli)
    assert "coreconf-m2m@2026-12-14" in text and "the SID file is older" not in text
    assert command in cli.model.sids
    assert [m["name"] for m in cli.catalog.modules].count("coreconf-m2m") == 1
    assert cli.module == "coreconf-m2m"


def test_find_local_takes_the_latest_revision_of_the_module_that_covers_the_sid():
    catalog = SidCatalog(["coreconf-m2m@2026-09-01.sid"])
    mod = catalog.find_local(10000203, [ROOT])               # a BME280 identity: its module is a file of this folder
    assert mod is not None and mod["name"] == "bme280"
    assert catalog.find_local(10000203, [ROOT]) is mod       # already loaded: not added twice
    assert catalog.find_local(12345678, [ROOT]) is None
    assert catalog.find_local(12345678, [os.path.join(ROOT, "no-such-folder")]) is None


TESTS = [value for name, value in sorted(globals().items()) if name.startswith("test_") and callable(value)]

if __name__ == "__main__":
    failed = 0
    for test in TESTS:
        try:
            test()
            print(f"ok    {test.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL  {test.__name__}: {e!r}")
    print(f"{len(TESTS) - failed}/{len(TESTS)} tests passed")
    sys.exit(1 if failed else 0)
