#!/usr/bin/env python3
"""Cockpit CLI — command-line interface for sensor monitoring.

Discovery of the modules of the device. The client first FETCHes the well-known
SID 70001, the list "module" of ietf-coreconf-well-known (draft-toutain-core-
restconf-coreconf-gateway): the answer gives the entry-point SID (with the
supported features and the revision) of every YANG module of the device. A device may also anticipate what
the client will ask next: the station adds /bootstrap to the same map,
{70001: [...], 62002: {...}}, and the client takes it instead of asking for the
bootstrap again, once the entry-point 62000 has told it which module is
coreconf-m2m.

The .sid and .yang of each module are found, by its entry-point SID, in the
folder of this program, then in $XDG_CACHE_HOME/cockpit/sid (default
~/.cache/cockpit/sid); a module found nowhere is looked up in the DNS (sid.yt, the
`dig` command must be installed): the DNS is then only the place where the files
are downloaded from, and they are kept in the cache folder.

A device that does not know the SID 70001 (CoAP 4.04) is handled as before: the
client FETCHes /bootstrap, and looks the transducer types that no --model file
covers (e.g. 10000203, a BME280) up in the DNS. This fallback goes away once every
device lists its modules; --no-well-known forces it. A SID that stays unknown is
listed as such and its values are ignored.
"""

__version__ = "1.8.0"

import asyncio
import argparse
import json
import logging
import os
import re
import time
import sys
import urllib.request
from pathlib import Path

try:                                    # line editing and history (arrows, Ctrl-R) for the prompt
    import readline
except ImportError:                     # e.g. Windows without pyreadline: plain input()
    readline = None

HISTORY_FILE = Path.home() / ".cockpit_history"
HISTORY_MAX = 500

import aiocoap

import cbor2 as cbor
from pycoreconf import CORECONFModel
from pycoreconf.sid_dns import query_sid as dns_query_sid


# Two modules are needed: coreconf-m2m carries the structure (containers,
# lists, leaves) and atmos the transducer-type identities. CORECONFModel
# merges several SID files into a single SID table.
DEFAULT_SID_FILES = ["coreconf-m2m@2026-12-14", "atmos@2026-08-24"]

# default-unit / default-precision / default-category are YANG extensions, and
# SID files carry no extension data — so they are read straight from the YANG
# module the SID file designates. Each identity body is a flat list of
# statements (no nested braces), which keeps the parsing to one regex.
_IDENTITY_RE = re.compile(r"identity\s+([\w.-]+)\s*\{([^}]*)\}", re.S)
_DEFAULT_EXT_RE = re.compile(r"ccm2m:(default-unit|default-precision|default-category)\s+\"([^\"]*)\"")


# ietf-coreconf-well-known: the module itself, and its list "module". A FETCH of the list answers
# {70001: [{1: entry-point, 2: [feature, ...], 3: revision}, ...]}: the keys of an entry are the deltas from the
# SID of the list (1 = leaf entry-point 70002, 2 = leaf-list feature 70003, 3 = leaf revision 70004); feature
# and revision may be absent.
WELL_KNOWN_MODULE_SID = 70000
WELL_KNOWN_SID = 70001
_ENTRY_POINT_KEY = 1
_FEATURE_KEY = 2
_REVISION_KEY = 3

# SID and YANG files learned through the DNS (sid.yt) are kept here.
SID_CACHE_DIR = (Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
                 / "cockpit" / "sid")


def _download(url: str, timeout: float = 10.0) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read()


def _derive_yang_url(sid_url: str) -> str | None:
    """The .yang next to a .sid URL — used when the DNS carries no yang= key."""
    return sid_url[:-len(".sid")] + ".yang" if sid_url.endswith(".sid") else None


class FetchError(RuntimeError):
    """A FETCH the device answered with an error code (``code`` is the CoAP code)."""

    def __init__(self, instance_id, code):
        super().__init__(f"FETCH {instance_id}: {code}")
        self.code = code


def _revision_text(revision) -> str | None:
    """A revision of the list "module", 4 bytes with one nibble per digit (h'20260901'), as YYYY-MM-DD."""
    if isinstance(revision, bytes) and len(revision) == 4 and revision.hex().isdigit():
        text = revision.hex()
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return None


def parse_well_known(payload: bytes) -> tuple[list[dict], dict]:
    """
    Decode the answer to a FETCH of the well-known SID 70001.

    Returns (modules, anticipated). ``modules`` is the list of the modules of the device, each
    {"entry_point": SID, "features": [SID, ...], "revision": "YYYY-MM-DD" or None}. ``anticipated`` is whatever else the
    map holds, {SID: value}: what the device sent before it was asked, e.g. the bootstrap
    {62002: {...}}. Raises ValueError when the answer is not the list (a device that does not
    implement it may answer with the CBOR value undefined).
    """
    data = cbor.loads(payload)
    if not isinstance(data, dict) or not isinstance(data.get(WELL_KNOWN_SID), list):
        raise ValueError("the answer is not the list of modules")
    modules = []
    for entry in data[WELL_KNOWN_SID]:
        if not isinstance(entry, dict) or not isinstance(entry.get(_ENTRY_POINT_KEY), int):
            raise ValueError("an entry of the list of modules has no entry-point")
        features = entry.get(_FEATURE_KEY, [])
        if not isinstance(features, list):
            raise ValueError("the features of an entry of the list of modules are not a list")
        modules.append({"entry_point": entry[_ENTRY_POINT_KEY], "features": features,
                        "revision": _revision_text(entry.get(_REVISION_KEY))})
    anticipated = {sid: value for sid, value in data.items() if sid != WELL_KNOWN_SID}
    return modules, anticipated


def _no_data(precision: int | None) -> str:
    if not precision:  # unknown precision, or no decimals at all
        return '---'
    return f"---.{'-' * precision}"


class SidCatalog:
    """
    The loaded SID files, indexed by the SID ranges they own.

    A device answers identityref leaves with bare SID numbers. Going from such
    a number back to the module that assigned it — and from there to the YANG
    file holding the default-unit/default-precision extensions — is what this
    class is for. No product module name is hardcoded anywhere: a station built
    on another module works as soon as its .sid and .yang are supplied.
    """

    def __init__(self, sid_files: list[str]):
        self.modules = []  # one record per SID file, in load order
        self._defaults = {}  # module name -> {identity: {...}}, parsed on demand
        for path in sid_files:
            self._add(path)

    def _add(self, path) -> dict:
        """Read one SID file and register the module it describes."""
        meta = json.loads(Path(path).read_text())
        meta = meta.get("ietf-sid-file:sid-file", meta)
        self.modules.append({
            "path": Path(path),
            "name": meta.get("module-name", ""),
            "revision": meta.get("module-revision", ""),
            # entry-point and size are JSON strings, not numbers.
            "ranges": [(int(r["entry-point"]), int(r["entry-point"]) + int(r["size"]))
                       for r in meta.get("assignment-range", [])],
            "dependencies": {d["module-name"]: d["module-revision"]
                             for d in meta.get("dependency-revision", [])},
        })
        return self.modules[-1]

    def feature_names(self, mod: dict, features: list[int]) -> list[str]:
        """The names of the features, from the .sid file of their module; the SID when it has no such item."""
        meta = json.loads(mod["path"].read_text())
        meta = meta.get("ietf-sid-file:sid-file", meta)
        names = {int(i["sid"]): i["identifier"] for i in meta.get("item", []) if i.get("namespace") == "feature"}
        return [names.get(f, str(f)) for f in features]

    def learn(self, sid: int, cache_dir: Path = SID_CACHE_DIR) -> dict | None:
        """
        Find the module owning *sid* in the DNS and make it available locally.

        Asks sid.yt for the SID, downloads the .sid (repository= key) and the
        .yang (yang= key, else the repository URL with .yang for .sid) into
        *cache_dir* under their canonical name, and registers the module. When
        the DNS or the download fails, a copy kept from an earlier run is used.
        Returns the module record, or None when the SID stays unknown.
        """
        if self.module_of(sid) is not None:
            return None

        def covers(meta: dict) -> bool:
            return any(int(r["entry-point"]) <= sid < int(r["entry-point"]) + int(r["size"])
                       for r in meta.get("assignment-range", []))

        result = dns_query_sid(sid)
        fields = result.get("fields", {})
        sid_url = fields.get("repository")
        if result.get("status") == "registered" and sid_url:
            try:
                sid_bytes = _download(sid_url)
                meta = json.loads(sid_bytes)
                meta = meta.get("ietf-sid-file:sid-file", meta)
                if not covers(meta):
                    raise ValueError(f"{sid_url} does not assign SID {sid}")
                name, revision = meta["module-name"], meta["module-revision"]
                cache_dir.mkdir(parents=True, exist_ok=True)
                sid_path = cache_dir / f"{name}@{revision}.sid"
                sid_path.write_bytes(sid_bytes)

                yang_url = fields.get("yang") or _derive_yang_url(sid_url)
                yang_note = "no yang= key and no .sid URL to derive it from"
                if yang_url:
                    try:
                        yang_bytes = _download(yang_url)
                        (cache_dir / f"{name}@{revision}.yang").write_bytes(yang_bytes)
                        found = re.search(r"revision\s+(\d{4}-\d{2}-\d{2})", yang_bytes.decode())
                        yang_note = yang_url
                        if found and found.group(1) != revision:
                            yang_note += (f"  (warning: its latest revision is {found.group(1)}, "
                                          f"the SID file is {revision})")
                    except Exception as e:
                        yang_note = f"{yang_url} could not be downloaded ({e})"
                print(f"  DNS: SID {sid} → {result['fqdn']}")
                print(f"       {name}@{revision}.sid  ← {sid_url}")
                print(f"       {name}@{revision}.yang ← {yang_note}")
                return self._add(sid_path)
            except Exception as e:
                print(f"  DNS: SID {sid} resolved but its files could not be loaded: {e}")
        else:
            print(f"  DNS: SID {sid} → {result.get('fqdn')}: {result.get('status')}")

        # DNS unavailable or the module not published: reuse a copy from a previous run
        for path in sorted(cache_dir.glob("*.sid")):
            try:
                meta = json.loads(path.read_text())
                if covers(meta.get("ietf-sid-file:sid-file", meta)):
                    print(f"  cache: SID {sid} → {path}")
                    return self._add(path)
            except Exception:
                continue
        return None

    def find_local(self, sid: int, folders=None) -> dict | None:
        """
        Find the module whose entry-point or range covers *sid* among the SID files of *folders* (this
        program's folder, then the cache folder of the DNS) and register it. The most recent revision
        of a module wins. Returns the module record, or None.
        """
        if self.module_of(sid) is not None:
            return self.module_of(sid)
        found = None
        for folder in (folders if folders is not None else [Path(__file__).resolve().parent, SID_CACHE_DIR]):
            for path in sorted(Path(folder).glob("*.sid"), reverse=True):
                try:
                    meta = json.loads(path.read_text())
                    meta = meta.get("ietf-sid-file:sid-file", meta)
                    if any(int(r["entry-point"]) <= sid < int(r["entry-point"]) + int(r["size"])
                           for r in meta.get("assignment-range", [])):
                        found = path if found is None or str(path.name) > str(found.name) else found
                except Exception:
                    continue
            if found is not None:
                return self._add(found)
        return None

    def use_revision(self, mod: dict, revision: str, folders=None) -> dict | None:
        """
        Replace *mod* by the *revision* of the same module, the one the device has, when its SID file is next to
        the loaded one, in this program's folder or in the cache. Returns the new record, or None: *mod* stays.
        """
        name = f"{mod['name']}@{revision}.sid"
        if folders is None:
            folders = [mod["path"].parent, Path(__file__).resolve().parent, SID_CACHE_DIR]
        for folder in folders:
            path = Path(folder) / name
            if path.is_file():
                new = self._add(path)
                self.modules.pop()
                self.modules[self.modules.index(mod)] = new     # the order of the modules stays
                self._defaults.pop(mod["name"], None)
                return new
        return None

    def module_of(self, sid: int | None) -> dict | None:
        """The module whose assignment-range covers *sid*."""
        if sid is None:
            return None
        for mod in self.modules:
            if any(low <= sid < high for low, high in mod["ranges"]):
                return mod
        return None

    @staticmethod
    def yang_path(mod: dict) -> Path:
        """The YANG module a SID file designates, sitting alongside it."""
        return mod["path"].parent / f"{mod['name']}@{mod['revision']}.yang"

    def describe(self):
        """Show which SID file owns which range, and the YANG module behind it."""
        print("\n  Loaded models")
        for mod in self.modules:
            ranges = ", ".join(f"{low}..{high - 1}" for low, high in mod["ranges"]) or "—"
            yang = self.yang_path(mod)
            state = yang.name if yang.exists() else f"{yang.name} (missing)"
            print(f"    {mod['path'].name:<30} SID {ranges:<22} → {state}")
            if not yang.exists():
                print(f"      Warning: default units and precisions for "
                      f"{mod['name']} unavailable — only the device's overrides apply.")

    def check_dependencies(self):
        """Warn when the loaded SID files disagree on a module revision."""
        loaded = {mod["name"]: mod["revision"] for mod in self.modules}
        for mod in self.modules:
            for name, revision in mod["dependencies"].items():
                if name in loaded and loaded[name] != revision:
                    print(f"  Warning: {mod['path'].name} depends on "
                          f"{name}@{revision}, but {name}@{loaded[name]} is loaded.")

    def resolve_identity(self, sid: int | None, identity: str) -> tuple[dict | None, dict]:
        """
        Walk a SID number back to its module and the defaults it declares.

        Returns (module record, {unit, precision, category}) — the module is
        None when no loaded SID file claims that number.
        """
        mod = self.module_of(sid)
        if mod is None:
            return None, {}
        return mod, self._module_defaults(mod).get(identity.split(':')[-1], {})

    def _module_defaults(self, mod: dict) -> dict:
        cached = self._defaults.get(mod["name"])
        if cached is not None:
            return cached

        yang = self.yang_path(mod)
        defaults = {}
        if not yang.exists():
            # Without the module the extensions are simply out of reach; the
            # overrides the device does send still apply, so carry on.
            # describe() is what reports the missing file to the user.
            pass
        else:
            for name, body in _IDENTITY_RE.findall(yang.read_text()):
                ext = dict(_DEFAULT_EXT_RE.findall(body))
                precision = ext.get("default-precision")
                defaults[name] = {
                    "unit": ext.get("default-unit"),
                    "precision": int(precision) if precision is not None else None,
                    "category": ext.get("default-category"),
                }
        self._defaults[mod["name"]] = defaults
        return defaults


# A class A device (LoRaWAN) hears a request after its next uplink: an answer takes up to a cycle of 60 s, more when
# other messages wait before it, and a frame can be lost on the radio. A request without answer is sent again.
TIMEOUT_S = 240.0       # an answer is given up after that long
RETRANSMIT_S = 75.0     # the request is sent again when nothing came for that long...
RETRIES = 2             # ...this many times: the last copy within EXCHANGE_LIFETIME (247 s), answered only once


class CockpitCLI:
    def __init__(self, host: str, port: int | None, sid_files: list[str], timeout: float = TIMEOUT_S,
                 well_known: bool = True, retransmit: float = RETRANSMIT_S, retries: int = RETRIES):
        self.retransmit = retransmit
        self.retries = retries
        self.well_known = well_known  # False: do not ask for the list of modules, use the DNS
        self.host = host
        self.port = port
        self.sid_files = sid_files
        self.timeout = timeout
        self.model = None
        self.catalog = None
        self.module = None            # structure module, i.e. the XPath prefix
        self.ds = None
        self.protocol = None
        self.filters = []  # ordered list of sensor filters
        self.reference_epoch = 0      # bootstrap/reference-epoch
        self.minimal_step = 1         # bootstrap/minimal-step, in seconds
        self._follow_tasks = {}  # idx -> asyncio.Task
        self._alert_tasks = {}   # idx -> asyncio.Task
        self._registrations = {}  # ("follow"|"alert", idx) -> the request that registered the observation
        self._stopping = {}       # ("follow"|"alert", idx) -> asyncio.Task of the deregistration

    def _structure_module(self) -> str:
        """The module defining the data tree, as opposed to the identity modules."""
        for mod in self.catalog.modules:
            if f"/{mod['name']}:bootstrap" in self.model.sids:
                return mod["name"]
        raise RuntimeError("no loaded module defines the bootstrap container")

    def _remote(self) -> str:
        port_str = f":{self.port}" if self.port else ""
        return f"{self.host}{port_str}"

    def _coap_request(self, path: str, payload: bytes) -> aiocoap.Message:
        req = aiocoap.Message(transport_tuning=aiocoap.Unreliable, code=aiocoap.FETCH, payload=payload)
        req.opt.uri_path = (path,)
        req.opt.content_format = 140
        req.opt.accept = 140
        req.unresolved_remote = self._remote()
        return req

    async def _response(self, request, message: aiocoap.Message):
        """The response of a NON request made with handle_blockwise=False.

        aiocoap only retransmits CON requests, and the SCHC Rules of the device carry no ACK. While nothing comes,
        the same message is sent again, with its Message ID and its token: the device processes it once and gives
        the same answer (RFC 7252, 4.5), and an Observe registration is not made twice.
        """
        again = asyncio.ensure_future(self._retransmit(message, request.response))
        try:
            return await asyncio.wait_for(request.response, timeout=self.timeout)
        except asyncio.TimeoutError:
            raise asyncio.TimeoutError(f"no answer after {self.timeout:g} s") from None
        finally:
            again.cancel()

    async def _retransmit(self, message: aiocoap.Message, response):
        for attempt in range(1, self.retries + 1):
            await asyncio.sleep(self.retransmit)
            if response.done() or message.mid is None:          # answered, or not sent over UDP
                return
            for interface in self.protocol.request_interfaces:
                transport = getattr(getattr(interface, "token_interface", None), "message_interface", None)
                if transport is not None:
                    print(f"  … no answer after {attempt * self.retransmit:g} s, "
                          f"sending the request again ({attempt}/{self.retries})")
                    transport.send(message)
                    break

    async def _request(self, message: aiocoap.Message):
        """Send a NON request and return its response."""
        response = await self._response(self.protocol.request(message, handle_blockwise=False), message)
        block2 = response.opt.block2
        if block2 is not None and block2.more:      # a server that cuts its answers: let aiocoap collect them
            whole = message.copy(mid=None, token=b"")
            response = await asyncio.wait_for(self.protocol.request(whole).response, timeout=self.timeout)
        return response

    async def _fetch(self, instance_id) -> bytes:
        """FETCH one instance identifier and return the raw CORECONF payload.

        A FETCH always answers with the whole sub-tree below the requested
        node; there is no way to ask for less.
        """
        req = self._coap_request("c", cbor.dumps(instance_id))
        resp = await self._request(req)
        if not resp.code.is_successful():
            raise FetchError(instance_id, resp.code)
        return resp.payload

    async def init(self):
        paths = [f if f.endswith('.sid') else f"{f}.sid" for f in self.sid_files]
        self.sid_paths = list(paths)  # grows when a module is learned through the DNS
        self.catalog = SidCatalog(paths)
        self.catalog.check_dependencies()
        self.model = CORECONFModel(paths)
        self.module = self._structure_module()
        self.protocol = await aiocoap.Context.create_client_context()

    async def _well_known(self) -> tuple[list[dict], dict] | None:
        """
        FETCH the well-known SID 70001: the modules of the device, and what it sent with them.

        Returns (modules, anticipated) as parse_well_known() does, or None when the device does not
        implement the list: CoAP 4.04, or an answer that is not the list. Any other error is raised.
        """
        try:
            payload = await self._fetch(WELL_KNOWN_SID)
        except FetchError as e:
            if e.code == aiocoap.NOT_FOUND:
                return None
            raise
        try:
            return parse_well_known(payload)
        except Exception as e:
            print(f"  well-known: the answer cannot be read ({e})")
            return None

    def _load_modules(self, modules: list[dict]):
        """
        Make the SID file of every module of the device available, and decode with all of them.

        Looks for each entry-point SID in the local files, then in the cache; only a module found
        nowhere is looked up in the DNS, which gives the place to download its files from.
        """
        print("\n  Modules of the device (ietf-coreconf-well-known)")
        learned = []
        loaded = {str(mod["path"]) for mod in self.catalog.modules}
        for m in modules:
            sid, wanted = m["entry_point"], m["revision"]
            if sid == WELL_KNOWN_MODULE_SID:
                print(f"    {sid:>9}  ietf-coreconf-well-known" + (f"@{wanted}" if wanted else ""))
                continue
            known = self.catalog.module_of(sid) is not None
            mod = self.catalog.find_local(sid)
            if mod is None:
                mod = self.catalog.learn(sid)
            if mod is not None and wanted and mod["revision"] < wanted:
                mod = self.catalog.use_revision(mod, wanted) or mod
            if mod is not None and (not known or str(mod["path"]) not in loaded):
                learned.append(mod)
            if mod is None:
                print(f"    {sid:>9}  unknown module: its values will be ignored")
                continue
            note = ""
            if wanted and mod["revision"] < wanted:
                note = f"  (warning: the device has revision {wanted}, the SID file is older)"
            if m["features"]:
                note = f"  features: {', '.join(self.catalog.feature_names(mod, m['features']))}{note}"
            print(f"    {sid:>9}  {mod['name']}@{mod['revision']}{note}")
        if learned:
            self.sid_paths = [str(mod["path"]) for mod in self.catalog.modules]
            self.model = CORECONFModel(self.sid_paths)
            self.module = self._structure_module()

    async def bootstrap(self) -> list:
        """
        Read the device's bootstrap container.

        With ietf-coreconf-well-known one request is enough: the list of modules (SID 70001) tells
        which module is the structure one, and a device that anticipates adds /bootstrap to the same
        answer: it is used, and not asked for again. Otherwise (the device answers 4.04, or
        --no-well-known) the bootstrap is read with a FETCH, and the DNS gives the modules of the
        transducer types that no model covers.

        The whole sub-tree comes back: the scalar leaves (reference-epoch,
        uptime, minimal-step) together with the inventory entries. The
        inventory is also the discovery list — it enumerates every transducer
        the device knows, so the transducers list itself need not be walked.
        """
        self.catalog.describe()

        discovered = await self._well_known() if self.well_known else None
        if discovered is not None:
            modules, anticipated = discovered
            self._load_modules(modules)
            bootstrap_sid = self.model.sids[f"/{self.module}:bootstrap"]
            if bootstrap_sid in anticipated:
                payload = cbor.dumps({bootstrap_sid: anticipated[bootstrap_sid]})
                print(f"\n  {self.module}:bootstrap came with the list of modules: no second request.")
            else:
                payload = await self._fetch(bootstrap_sid)
            self.ds = self.model.create_datastore_from_cbor(payload)
        else:
            if self.well_known:
                print(f"\n  well-known: SID {WELL_KNOWN_SID} not known by the device (4.04): "
                      "falling back to the bootstrap and the DNS.")
            payload = await self._fetch(self.model.sids[f"/{self.module}:bootstrap"])
            self.ds = self.model.create_datastore_from_cbor(payload)
            self._learn_from_dns(payload)

        self.reference_epoch = self._leaf(f"/{self.module}:bootstrap/reference-epoch", 0)
        self.minimal_step = self._leaf(f"/{self.module}:bootstrap/minimal-step", 1) or 1
        uptime = self._leaf(f"/{self.module}:bootstrap/uptime", None)

        epoch_date = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.reference_epoch))
        print(f"\n  {self.module}:bootstrap")
        print(f"    reference-epoch  {self.reference_epoch}  ({epoch_date})"
              "   ← origin of every timestamp in the model")
        print(f"    uptime           {uptime} s")
        print(f"    minimal-step     {self.minimal_step} s"
              "   ← floor for history/step")

        self.filters = self._hydrate_inventory()
        return self.filters

    def _unknown_identity_sids(self) -> list[int]:
        """Transducer types of the inventory that no loaded SID file explains.

        The datastore keeps such a type as a bare number in the entry key
        ([type='10000203']) instead of an identity name."""
        inv = f"/{self.module}:bootstrap/inventory"
        found = []
        for f in self.ds.predicates(inv) or []:
            raw = re.fullmatch(r"\[type='(\d+)'\]", f)
            if raw:
                found.append(int(raw.group(1)))
        return found

    def _learn_from_dns(self, payload: bytes):
        """
        Look the unknown transducer types up in the DNS (sid.yt), download the
        .sid and .yang of their modules, and decode the answer again with them.
        """
        unknown = self._unknown_identity_sids()
        if not unknown:
            return
        print("\n  Inventory SIDs not covered by the loaded models: "
              + ", ".join(str(s) for s in unknown))
        learned = [m for m in (self.catalog.learn(sid) for sid in unknown) if m]
        if not learned:
            return
        self.sid_paths += [str(m["path"]) for m in learned]
        self.model = CORECONFModel(self.sid_paths)
        self.module = self._structure_module()
        self.ds = self.model.create_datastore_from_cbor(payload)

    def _leaf(self, xpath: str, default):
        try:
            value = self.ds[xpath]
        except Exception:
            return default
        return default if value is None else value

    def _hydrate_inventory(self) -> list:
        """
        Resolve unit and precision for every inventory entry, once.

        bootstrap/inventory carries unit-override / precision-override only
        where the device departs from the default declared on its
        transducer-type identity — in practice the station sends none at all.
        Writing the identity defaults in here, locally, turns every later read
        into a plain lookup instead of a fallback scattered over each call site.

        The hydrated container never leaves the client: bootstrap is
        config false, and sending it back would present defaults as overrides.
        """
        inv = f"/{self.module}:bootstrap/inventory"
        filters = []
        unresolved = []

        print(f"\n  {self.module}:bootstrap/inventory — SID → module → YANG defaults resolution")
        print(f"  {'SID':>9}  {'Identity':<34} {'Module':<14} {'Unit':<8} {'Prec.':>6}  Category")
        print("  " + "─" * 92)

        unknown = []

        for f in self.ds.predicates(inv) or []:
            entry = self.ds[inv + f]
            if entry is None:
                # No loaded SID file claims this identity: pycoreconf keeps the
                # raw SID in the key (e.g. [type='10000203']) but cannot resolve
                # the entry. Keep the SID as is rather than failing, so a device
                # may announce a module this client has not got yet.
                raw = re.fullmatch(r"\[type='(\d+)'\]", f)
                sid = int(raw.group(1)) if raw else None
                filters.append(f)
                print(f"  {sid if sid is not None else '?':>9}  {'(unknown SID)':<34} "
                      f"{'?':<14} {'—':<8} {'—':>6}  —")
                unknown.append(sid)
                continue
            identity = entry.get('type', '')
            # Address entries by their module-qualified identity: the short
            # form predicates() returns cannot be encoded back into a SID.
            qualified = f"[type='{identity}']"
            filters.append(qualified)

            sid = self.model.sids.get(identity)
            mod, defaults = self.catalog.resolve_identity(sid, identity)

            patch = {}
            if 'unit-override' not in entry and defaults.get('unit') is not None:
                patch['unit-override'] = defaults['unit']
            if 'precision-override' not in entry and defaults.get('precision') is not None:
                patch['precision-override'] = defaults['precision']
            if patch:
                self.ds[inv + qualified] = patch

            # A starred value came from the device as an override; a bare one
            # is the default the identity declares in its YANG module.
            hydrated = self.ds[inv + qualified]
            unit = hydrated.get('unit-override')
            precision = hydrated.get('precision-override')
            unit_str = '—' if unit is None else unit + ('' if 'unit-override' in patch else '*')
            prec_str = '—' if precision is None else f"{precision}" + ('' if 'precision-override' in patch else '*')
            print(f"  {sid if sid is not None else '?':>9}  {identity:<34} "
                  f"{(mod['name'] if mod else '?'):<14} {unit_str:<8} {prec_str:>6}  "
                  f"{defaults.get('category') or '—'}")

            # A raw integer means nothing without a precision to scale it by:
            # no override, no default, no value. Better a blank than a number
            # silently read at 10^0.
            if precision is None:
                unresolved.append((sid, identity))

        print("  " + "─" * 92)
        print("  * override sent by the device; without a star, default value read from the "
              "YANG module.")
        print("    The inventory completed this way stays local: bootstrap is config false and "
              "is never sent back.")

        for sid in unknown:
            print(f"  Warning: SID {sid} — no loaded SID file covers it; load the .sid of "
                  f"its module to get its identity, unit and precision. Values ignored.")

        for sid, identity in unresolved:
            print(f"  Warning: SID {sid} ({identity}) — no precision-override and no "
                  f"default-precision; values ignored.")

        return filters

    def _sensor(self, idx: int) -> tuple[str, str, str, int | None]:
        """
        (filter, short type, unit, precision) for sensor idx (1-based).

        A precision of None means the inventory resolved none — neither an
        override nor an identity default — so the raw values cannot be scaled.
        """
        f = self.filters[idx - 1]
        entry = self.ds[f"/{self.module}:bootstrap/inventory{f}"]
        if entry is None:
            # SID of a module that is not loaded: only the raw SID is known
            raw = re.fullmatch(r"\[type='(\d+)'\]", f)
            return f, (raw.group(1) if raw else '?'), '', None
        return (f,
                entry.get('type', '?').split(':')[-1],
                entry.get('unit-override', ''),
                entry.get('precision-override'))

    def _scaled(self, raw, unit: str, precision: int | None) -> str:
        """Raw integer rendered at its precision, or a blank when unusable."""
        if raw is None or precision is None:
            return _no_data(precision)
        return f"{raw / 10 ** precision} {unit}".rstrip()

    def _local_time(self, timestamp) -> str:
        """Format a device timestamp, which is relative to reference-epoch."""
        if timestamp is None:
            return time.strftime('%H:%M:%S')
        return time.strftime('%H:%M:%S', time.localtime(self.reference_epoch + timestamp))

    def _check_idx(self, idx: int) -> bool:
        if idx < 1 or idx > len(self.filters):
            print(f"  Error: sensor {idx} does not exist (1–{len(self.filters)})")
            return False
        return True

    # ------------------------------------------------------------------ #
    # Commands                                                              #
    # ------------------------------------------------------------------ #

    def cmd_list(self):
        print()
        print(f"  {'#':>3}  {'Type':<28} {'Unit':<8} {'Prec.':>5}  Filter")
        print("  " + "─" * 78)
        for i in range(1, len(self.filters) + 1):
            try:
                f, m_type, unit, precision = self._sensor(i)
            except Exception:
                f, m_type, unit, precision = self.filters[i - 1], '?', '', None
            prec_str = '—' if precision is None else f"{precision}"
            print(f"  {i:>3}  {m_type:<28} {unit or '—':<8} {prec_str:>5}  {f}")
        print()

    async def cmd_refresh(self, idx: int):
        if not self._check_idx(idx):
            return

        f, m_type, unit, precision = self._sensor(idx)
        db_xpath = f"{self.module}:transducers/transducer"
        xpath = f"/{db_xpath}{f}/quantity/value"

        # Only the "value" leaf is fetched: timestamp and timestamp-source
        # are not needed for a plain refresh, and statistics are a sibling
        # fetched by cmd_stat.
        target_sid, key_values = self.ds._resolve_xpath(xpath)
        payload = await self._fetch([target_sid] + key_values)
        decoded = self.model.decode(payload)
        raw = next(iter(decoded.values()), None)
        if isinstance(raw, str):
            raw = int(raw)

        self.ds[db_xpath + f] = {"quantity": {"value": raw}}

        ts = self._local_time(None)
        print(f"  [{idx}] {m_type}: {self._scaled(raw, unit, precision)}  ({ts})")
        if precision is None:
            print(f"       unknown precision — raw {raw}, not converted.")

    async def cmd_stat(self, idx: int):
        if not self._check_idx(idx):
            return

        f, m_type, unit, precision = self._sensor(idx)
        db_xpath = f"{self.module}:transducers/transducer"
        xpath = f"/{db_xpath}{f}/statistics"

        target_sid, key_values = self.ds._resolve_xpath(xpath)
        payload = await self._fetch([target_sid] + key_values)
        data = self.model.decode(payload)
        stats = next(iter(data.values()), {}) or {}

        self.ds[db_xpath + f] = {'statistics': stats}

        def fmt(raw):
            return self._scaled(raw, unit, precision)

        print(f"\n  [{idx}] Statistics — {m_type}:")
        if precision is None:
            print("    unknown precision — values not converted.")
        print(f"    min:     {fmt(stats.get('min'))}")
        print(f"    max:     {fmt(stats.get('max'))}")
        print(f"    mean:    {fmt(stats.get('mean'))}")
        print(f"    median:  {fmt(stats.get('median'))}")
        print(f"    σ:       {fmt(stats.get('stdev'))}")
        print(f"    n:       {stats.get('sample-count', '---')}")
        print()

    async def cmd_stop(self, idx: int):
        """Stop the observations of sensor idx and tell the device (RFC 7641, 3.6).

        The deregistration runs in the background: the device hears it after its next uplink.
        """
        stopped = False
        for kind, tasks in (("follow", self._follow_tasks), ("alert", self._alert_tasks)):
            task = tasks.pop(idx, None)
            if task is None or task.done():
                continue
            stopped = True
            registration = self._registrations.pop((kind, idx), None)
            task.cancel()
            if registration is not None:
                print(f"  [{idx}] telling the device to stop the {kind} (answered after its next uplink)…")
                self._stopping[(kind, idx)] = asyncio.ensure_future(
                    self._deregister(kind, idx, registration, task))
        if not stopped:
            print(f"  Sensor {idx} not observed.")

    async def _deregister(self, kind: str, idx: int, registration: aiocoap.Message, observer: asyncio.Task):
        """The FETCH of the registration with Observe 1 and its token: the device removes the observation."""
        await asyncio.wait([observer])          # it has given up its interest in the token
        if not registration.token:              # the registration never left
            return
        try:
            for _ in range(1 + self.retries):
                message = self._coap_request("s", registration.payload)
                message.opt.observe = 1
                self._keep_token(message, registration.token)
                response = await self._response(self.protocol.request(message, handle_blockwise=False), message)
                if response.opt.observe is None:
                    break                       # else a notification that was on its way: ask again
            if response.opt.observe is not None:
                print(f"  [{idx}] {kind}: the device still notifies")
            elif response.code.is_successful():
                print(f"  [{idx}] the device stopped the {kind}.")
            else:
                print(f"  [{idx}] the device refused to stop the {kind}: {response.code}")
        except Exception as e:
            print(f"  [{idx}] {kind} not confirmed stopped: {e}")

    def _keep_token(self, message: aiocoap.Message, token: bytes):
        """Have aiocoap send `message` with `token`: it draws a new one for every request."""
        message.cockpit_token = token
        for manager in self.protocol.request_interfaces:
            if not hasattr(manager, "next_token") or hasattr(manager, "cockpit_request"):
                continue
            manager.cockpit_request = manager.request

            def request(pipe, manager=manager):
                wanted = getattr(pipe.request, "cockpit_token", None)
                if wanted is None:
                    return manager.cockpit_request(pipe)
                manager.next_token = lambda: wanted
                try:
                    manager.cockpit_request(pipe)
                finally:
                    del manager.next_token

            manager.request = request

    async def _after_stop(self, kind: str, idx: int):
        """A new observation waits for the removal of the former one, whose late copy would remove it."""
        pending = self._stopping.get((kind, idx))
        if pending is not None and not pending.done():
            print(f"  [{idx}] waiting for the former {kind} to be stopped…")
            await asyncio.wait([pending])

    async def cmd_follow(self, idx: int, step: int | None = None, max_samples: int = 3):
        if not self._check_idx(idx):
            return

        log = logging.getLogger(f"follow[{idx}]")
        obs = None

        # history/step is in seconds and must be at least bootstrap/minimal-step:
        # the device refreshes no faster than that, and a shorter step only
        # re-reads values it has not recomputed.
        requested = self.minimal_step if step is None else step
        step = max(requested, self.minimal_step)
        if step != requested:
            print(f"  [{idx}] step {requested} s < minimal-step, raised to {step} s.")

        try:
            await self._after_stop("follow", idx)
            f, m_type, unit, precision = self._sensor(idx)
            db_xpath = f"{self.module}:transducers/transducer"

            # 1. iPATCH — activate history notification on the sensor
            xpath_hist = f"/{db_xpath}{f}/notification-parameters/history"
            target_sid, key_values = self.ds._resolve_xpath(xpath_hist)
            ipatch_key = [target_sid] + key_values

            qualified_payload = {db_xpath + '/notification-parameters/history': {
                'step': step, 'max-samples': max_samples,
                'encoding': 'delta',
            }}
            ipatch_payload = cbor.dumps({tuple(ipatch_key): cbor.loads(
                self.model.encode(qualified_payload)
            )})

            patch_req = aiocoap.Message(
                transport_tuning=aiocoap.Unreliable,
                code=aiocoap.numbers.codes.Code(7),  # iPATCH
                payload=ipatch_payload,
            )
            patch_req.opt.uri_path = ('c',)
            patch_req.opt.content_format = 140
            patch_req.unresolved_remote = self._remote()

            resp = await self._request(patch_req)
            if not resp.code.is_successful():
                print(f"  iPATCH error: {resp.code}")
                return

            # 2. FETCH+Observe on /s for the time-series' "values" leaf-list
            # directly: the subscription is already transducer-specific, so
            # the "type" field carried by the full time-series entry would
            # only repeat what the client already knows.
            xpath_ts = f"/{self.module}:history/time-series{f}/values"
            log.debug("resolving xpath_ts: %s", xpath_ts)
            target_sid_ts, key_values_ts = self.ds._resolve_xpath(xpath_ts)
            instance_id = [target_sid_ts] + key_values_ts

            obs_req = aiocoap.Message(transport_tuning=aiocoap.Unreliable, code=aiocoap.FETCH,
                                      payload=cbor.dumps(instance_id))
            obs_req.opt.uri_path = ('s',)
            obs_req.opt.content_format = 140
            obs_req.opt.accept = 140
            obs_req.opt.observe = 0
            obs_req.unresolved_remote = self._remote()

            obs = self.protocol.request(obs_req, handle_blockwise=False)
            self._registrations[("follow", idx)] = obs_req
            first = await self._response(obs, obs_req)
            if not first.code.is_successful():
                print(f"  Observe error: {first.code}")
                return

            print(f"  [{idx}] {m_type} observation started (step {step} s, {max_samples} samples)")
            if precision is None:
                print(f"  [{idx}] unknown precision — received values will not be converted.")

            encoding = 'delta'  # matches the iPATCH payload above

            def _print_values(payload):
                log.debug("notification received: %d bytes payload=%s", len(payload), payload.hex())
                # Strip CoAP framing bytes (Observe + Content-Format options + 0xFF marker)
                # that may precede the actual CBOR payload in some aiocoap versions.
                ff = payload.find(b'\xff')
                if ff >= 0:
                    payload = payload[ff + 1:]
                try:
                    new_ds = self.model.create_datastore_from_cbor(payload)
                    values = new_ds[xpath_ts]
                    if not values:
                        return
                    log.debug("raw values: %r", values)
                    if encoding == 'delta' and isinstance(values, list):
                        decoded, acc = [], 0
                        for v in values:
                            acc += v
                            decoded.append(acc)
                        values = decoded
                    # The series is sent when its last sample is taken: that one is stamped
                    # with the time of arrival, and each earlier one is one step older.
                    now = time.time()

                    def _ts(age):
                        return time.strftime('%H:%M:%S', time.localtime(now - age))

                    if isinstance(values, list):
                        for i, v in enumerate(values):
                            ts = _ts((len(values) - 1 - i) * step)
                            print(f"  [{idx}] {m_type}: {self._scaled(v, unit, precision)}  ({ts})")
                    elif values is not None:
                        print(f"  [{idx}] {m_type}: {self._scaled(values, unit, precision)}  ({_ts(0)})")
                except Exception as e:
                    log.debug("decode error:", exc_info=True)
                    print(f"  [{idx}] notification decode error: {e}")

            log.debug("first observe response: code=%s, %d bytes", first.code, len(first.payload))
            _print_values(first.payload)  # empty first response is silently skipped

            async for resp in obs.observation:
                log.debug("observe notification: code=%s, %d bytes", resp.code, len(resp.payload))
                _print_values(resp.payload)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.debug("cmd_follow error:", exc_info=True)
            print(f"  [{idx}] error: {e}")
        finally:
            if obs is not None:
                if self._registrations.get(("follow", idx)) is obs_req:
                    del self._registrations[("follow", idx)]
                # obs.observation.cancel() sets cancelled=True, but the internal
                # generator (_run) only sees the flag on the next notification.
                # _stop_interest() forces it immediately: the next notification
                # will arrive with no handler registered and aiocoap will send
                # RST automatically.
                if obs.observation is not None:
                    try:
                        obs.observation.cancel()
                    except Exception:
                        pass
                try:
                    obs._stop_interest()
                except Exception:
                    pass
            print(f"  [{idx}] Observation stopped.")

    async def cmd_set(self, idx: int, value: int):
        """
        Write quantity/command of the actuator idx (an iPATCH; quantity/value is config false, what is measured),
        e.g. the colour of a RGB LED: one integer 0x00RRGGBB, red on bits 23..16, green on bits 15..8 and blue
        on bits 7..0.

        An actuator has no value to read back: the device answers 2.04 Changed when it has applied the
        value, 4.04 if the entry is not an actuator, 4.00 if the value is out of its range.
        """
        if not self._check_idx(idx):
            return
        f, m_type, unit, precision = self._sensor(idx)
        db_xpath = f"{self.module}:transducers/transducer"
        xpath_value = f"/{db_xpath}{f}/quantity/command"
        target_sid, key_values = self.ds._resolve_xpath(xpath_value)
        ipatch_payload = cbor.dumps({tuple([target_sid] + key_values): value})

        patch_req = aiocoap.Message(
            transport_tuning=aiocoap.Unreliable,
            code=aiocoap.numbers.codes.Code(7),  # iPATCH
            payload=ipatch_payload,
        )
        patch_req.opt.uri_path = ('c',)
        patch_req.opt.content_format = 140
        patch_req.unresolved_remote = self._remote()

        resp = await self._request(patch_req)
        if resp.code.is_successful():
            print(f"  [{idx}] {m_type} set to 0x{value:06X}  ({resp.code})")
        elif resp.code == aiocoap.numbers.codes.Code.NOT_FOUND:
            print(f"  [{idx}] {m_type} refused ({resp.code}): not an actuator of this device")
        else:
            print(f"  [{idx}] {m_type} refused: {resp.code}")

    async def cmd_alert(self, idx: int, t_min: float, t_max: float):
        """
        Set the sensor-alert thresholds of sensor idx, then observe the alert
        stream. Every notification is printed as soon as it arrives.

        t_min and t_max are in the sensor's unit; the device stores them as
        integers at the sensor's precision.
        """
        if not self._check_idx(idx):
            return

        log = logging.getLogger(f"alert[{idx}]")
        obs = None

        try:
            await self._after_stop("alert", idx)
            f, m_type, unit, precision = self._sensor(idx)
            if precision is None:
                print(f"  [{idx}] unknown precision — thresholds cannot be converted.")
                return
            if t_min >= t_max:
                print("  Error: min must be strictly less than max.")
                return
            raw_min = round(t_min * 10 ** precision)
            raw_max = round(t_max * 10 ** precision)
            db_xpath = f"{self.module}:transducers/transducer"

            # 1. iPATCH — set the thresholds on the sensor
            xpath_alert = f"/{db_xpath}{f}/notification-parameters/sensor-alert"
            target_sid, key_values = self.ds._resolve_xpath(xpath_alert)
            ipatch_key = [target_sid] + key_values

            qualified_payload = {db_xpath + '/notification-parameters/sensor-alert': {
                't-min': raw_min, 't-max': raw_max,
            }}
            ipatch_payload = cbor.dumps({tuple(ipatch_key): cbor.loads(
                self.model.encode(qualified_payload)
            )})

            patch_req = aiocoap.Message(
                transport_tuning=aiocoap.Unreliable,
                code=aiocoap.numbers.codes.Code(7),  # iPATCH
                payload=ipatch_payload,
            )
            patch_req.opt.uri_path = ('c',)
            patch_req.opt.content_format = 140
            patch_req.unresolved_remote = self._remote()

            resp = await self._request(patch_req)
            if not resp.code.is_successful():
                print(f"  iPATCH error: {resp.code}")
                return

            # 2. FETCH+Observe on /s for the sensor-alert notification's value
            xpath_val = f"/{self.module}:sensor-alert/target{f}/value"
            log.debug("resolving xpath_val: %s", xpath_val)
            target_sid_v, key_values_v = self.ds._resolve_xpath(xpath_val)

            obs_req = aiocoap.Message(transport_tuning=aiocoap.Unreliable, code=aiocoap.FETCH,
                                      payload=cbor.dumps([target_sid_v] + key_values_v))
            obs_req.opt.uri_path = ('s',)
            obs_req.opt.content_format = 140
            obs_req.opt.accept = 140
            obs_req.opt.observe = 0
            obs_req.unresolved_remote = self._remote()

            obs = self.protocol.request(obs_req, handle_blockwise=False)
            self._registrations[("alert", idx)] = obs_req
            first = await self._response(obs, obs_req)
            if not first.code.is_successful():
                print(f"  Observe error: {first.code}")
                return

            print(f"  [{idx}] {m_type} alert armed: "
                  f"{self._scaled(raw_min, unit, precision)} < value < "
                  f"{self._scaled(raw_max, unit, precision)}")

            def _print_alert(payload):
                log.debug("alert notification: %d bytes payload=%s", len(payload), payload.hex())
                ff = payload.find(b'\xff')
                if ff >= 0:
                    payload = payload[ff + 1:]
                if not payload:
                    return
                try:
                    value = self.model.create_datastore_from_cbor(payload)[xpath_val]
                    if value is None:
                        return
                    values = value if isinstance(value, list) else [value]
                    ts = time.strftime('%H:%M:%S')
                    for v in values:
                        print(f"\a  [{idx}] ALERT {m_type}: {self._scaled(v, unit, precision)}  ({ts})")
                except Exception as e:
                    log.debug("decode error:", exc_info=True)
                    print(f"  [{idx}] alert decode error: {e}")

            _print_alert(first.payload)  # empty first response is silently skipped

            async for resp in obs.observation:
                _print_alert(resp.payload)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.debug("cmd_alert error:", exc_info=True)
            print(f"  [{idx}] error: {e}")
        finally:
            if obs is not None:
                if self._registrations.get(("alert", idx)) is obs_req:
                    del self._registrations[("alert", idx)]
                if obs.observation is not None:
                    try:
                        obs.observation.cancel()
                    except Exception:
                        pass
                try:
                    obs._stop_interest()
                except Exception:
                    pass
            print(f"  [{idx}] Alert observation stopped.")

    # ------------------------------------------------------------------ #
    # REPL                                                                 #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _save_history():
        try:
            readline.write_history_file(HISTORY_FILE)
        except OSError:
            pass

    async def run(self):
        host_display = f"{self.host}:{self.port}" if self.port else self.host
        print(f"\nCockpit CLI — connecting to coap://{host_display} …")

        try:
            await self.init()
            await self.bootstrap()
        except Exception as e:
            print(f"Connection error: {e}")
            return

        print(f"Connected. {len(self.filters)} transducer(s) discovered, "
              f"minimal step {self.minimal_step} s.")
        self.cmd_list()
        print("Commands: list, refresh N, stat N, follow N [step] [n], alert N min max, set N 0xRRGGBB, stop N, quit"
              "  (or: l, r N, s N, f N, a N min max, c N 0xRRGGBB, q)")

        if readline:
            readline.set_history_length(HISTORY_MAX)
            try:
                readline.read_history_file(HISTORY_FILE)
            except OSError:
                pass                    # first run: no history yet
            import atexit
            atexit.register(self._save_history)

        loop = asyncio.get_event_loop()
        while True:
            print()                     # blank line outside the prompt, so readline redraws it correctly
            try:
                line = await loop.run_in_executor(None, lambda: input("cockpit> ").strip())
            except (EOFError, KeyboardInterrupt):
                print("\nGoodbye.")
                break

            if not line:
                continue

            parts = line.split()
            cmd = parts[0].lower()

            if cmd in ('quit', 'exit', 'q'):
                print("Goodbye.")
                break

            elif cmd in ('list', 'ls', 'l'):
                self.cmd_list()

            elif cmd in ('refresh', 'r'):
                if len(parts) < 2:
                    print("  Usage: refresh N")
                    continue
                try:
                    await self.cmd_refresh(int(parts[1]))
                except ValueError:
                    print(f"  Invalid number: {parts[1]}")
                except Exception as e:
                    print(f"  Error: {e}")

            elif cmd in ('stat', 'stats', 's'):
                if len(parts) < 2:
                    print("  Usage: stat N")
                    continue
                try:
                    await self.cmd_stat(int(parts[1]))
                except ValueError:
                    print(f"  Invalid number: {parts[1]}")
                except Exception as e:
                    print(f"  Error: {e}")

            elif cmd == 'stop':
                if len(parts) < 2:
                    print("  Usage: stop N")
                    continue
                try:
                    await self.cmd_stop(int(parts[1]))
                except ValueError:
                    print(f"  Invalid argument: {parts[1]}")

            elif cmd in ('follow', 'f'):
                if len(parts) < 2:
                    print("  Usage: follow N [step_s] [max_samples]")
                    continue
                try:
                    n = int(parts[1])
                    step = int(parts[2]) if len(parts) > 2 else None
                    samples = int(parts[3]) if len(parts) > 3 else 3
                    if n in self._follow_tasks and not self._follow_tasks[n].done():
                        print(f"  Sensor {n} already observed.")
                    else:
                        task = asyncio.ensure_future(self.cmd_follow(n, step, samples))
                        def _on_done(t, _idx=n):
                            if not t.cancelled() and t.exception():
                                print(f"  [{_idx}] task error: {t.exception()!r}")
                        task.add_done_callback(_on_done)
                        self._follow_tasks[n] = task
                except ValueError:
                    print(f"  Invalid argument: {' '.join(parts[1:])}")
                except Exception as e:
                    print(f"  Error: {e}")

            elif cmd in ('alert', 'a'):
                if len(parts) < 4:
                    print("  Usage: alert N min max")
                    continue
                try:
                    n = int(parts[1])
                    t_min, t_max = float(parts[2]), float(parts[3])
                    if n in self._alert_tasks and not self._alert_tasks[n].done():
                        print(f"  Sensor {n} alert already active (stop {n} first).")
                    else:
                        task = asyncio.ensure_future(self.cmd_alert(n, t_min, t_max))
                        def _on_alert_done(t, _idx=n):
                            if not t.cancelled() and t.exception():
                                print(f"  [{_idx}] task error: {t.exception()!r}")
                        task.add_done_callback(_on_alert_done)
                        self._alert_tasks[n] = task
                except ValueError:
                    print(f"  Invalid argument: {' '.join(parts[1:])}")
                except Exception as e:
                    print(f"  Error: {e}")

            elif cmd in ('set', 'c'):
                if len(parts) < 3:
                    print("  Usage: set N 0xRRGGBB   (the actuator N of the list, colour in hexadecimal)")
                    continue
                try:
                    n = int(parts[1])
                    value = int(parts[2].lstrip('#'), 16)      # hexadecimal: 0x002300, 002300 or #002300
                    if not 0 <= value <= 0xFFFFFF:
                        print(f"  Error: colour {parts[2]} is out of 0x000000..0xFFFFFF")
                        continue
                    await self.cmd_set(n, value)
                except ValueError:
                    print(f"  Invalid argument: {' '.join(parts[1:])}")
                except asyncio.TimeoutError:
                    print(f"  [{parts[1]}] no answer from the device")
                except Exception as e:
                    print(f"  Error: {e}")

            elif cmd in ('unfollow', 'uf'):
                if len(parts) < 2:
                    print("  Usage: unfollow N")
                    continue
                try:
                    await self.cmd_stop(int(parts[1]))
                except ValueError:
                    print(f"  Invalid argument: {parts[1]}")

            elif cmd == 'help':
                print("  list / l              — list sensors")
                print("  refresh N / r N       — read the value of sensor N")
                print("  stat N                — statistics for sensor N")
                print("  follow N [step] [n]   — observe sensor N in the background")
                print("                          step in seconds (default: minimal-step)")
                print("  alert / a N min max   — set thresholds on sensor N and print alerts as they arrive")
                print("                          min/max in the sensor's unit")
                print("  set / c N 0xRRGGBB    — write the colour of the actuator N (RGB LED); 0x00FF00 green,")
                print("                          0x008000 half of it, 0 off. The value is written, never read back")
                print("  stop N / uf N         — stop the observations and tell the device")
                print("  quit / q              — quit")

            else:
                print(f"  Unknown command: '{line}'. Type 'help' for help.")


def main():
    parser = argparse.ArgumentParser(description="Cockpit CLI — IoT sensor monitoring")
    parser.add_argument("--host",  default="[::1]",                  help="CoAP host (default: [::1])")
    parser.add_argument("--port",  type=int, default=None,           help="CoAP port")
    parser.add_argument("--model", nargs="+", default=DEFAULT_SID_FILES,
                        help="YANG/SID models to load (structure then identities); the other modules of "
                         "the device are found by their entry-point SID in this folder and in the cache, "
                         "else through the DNS")
    parser.add_argument("--no-well-known", action="store_true",
                        help="do not ask for the list of modules (SID 70001): read the bootstrap and "
                         "look the unknown transducer types up in the DNS, as before")
    parser.add_argument("--timeout", type=float, default=TIMEOUT_S,
                        help="give up an answer after that many seconds (default: %(default)g)")
    parser.add_argument("--retransmit", type=float, default=RETRANSMIT_S,
                        help="send a request again when no answer came for that many seconds (default: %(default)g)")
    parser.add_argument("--retries", type=int, default=RETRIES,
                        help="how many times a request is sent again (default: %(default)s; 0: never)")
    parser.add_argument("-v", "--verbose", action="store_true",         help="Verbose logs")
    args = parser.parse_args()

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG, format="%(levelname)s %(name)s: %(message)s")
    else:
        logging.disable(logging.CRITICAL)

    import aiocoap.meta
    print(f"cli v{__version__}  aiocoap v{aiocoap.meta.version}")

    cli = CockpitCLI(args.host, args.port, args.model, timeout=args.timeout, well_known=not args.no_well_known,
                     retransmit=args.retransmit, retries=args.retries)
    asyncio.run(cli.run())


if __name__ == "__main__":
    main()
