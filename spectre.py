#!/usr/bin/env python3
"""
███████╗██████╗ ███████╗ ██████╗████████╗██████╗ ███████╗
██╔════╝██╔══██╗██╔════╝██╔════╝╚══██╔══╝██╔══██╗██╔════╝
███████╗██████╔╝█████╗  ██║        ██║   ██████╔╝█████╗
╚════██║██╔═══╝ ██╔══╝  ██║        ██║   ██╔══██╗██╔══╝
███████║██║     ███████╗╚██████╗   ██║   ██║  ██║███████╗
╚══════╝╚═╝     ╚══════╝ ╚═════╝   ╚═╝   ╚═╝  ╚═╝╚══════╝
Bluetooth Spectrum Intelligence Scanner — Debian Linux Edition
"""

import asyncio, struct, sys, math, time, argparse, os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional, Dict, List, Tuple

# ── Auto-install deps ──────────────────────────────────────────────────────────
def _install(pkg):
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", pkg,
                           "--break-system-packages", "-q"])

try:
    from bleak import BleakScanner, BleakClient
    from bleak.backends.device import BLEDevice
    from bleak.backends.scanner import AdvertisementData
except ImportError:
    print("Installing bleak…"); _install("bleak")
    from bleak import BleakScanner, BleakClient
    from bleak.backends.device import BLEDevice
    from bleak.backends.scanner import AdvertisementData

try:
    from rich.console import Console
    from rich.table import Table
    from rich.live import Live
    from rich.panel import Panel
    from rich.text import Text
    from rich.columns import Columns
    from rich import box
except ImportError:
    print("Installing rich…"); _install("rich")
    from rich.console import Console
    from rich.table import Table
    from rich.live import Live
    from rich.panel import Panel
    from rich.text import Text
    from rich.columns import Columns
    from rich import box

console = Console()

# ── Constants ──────────────────────────────────────────────────────────────────
BATTERY_UUID   = "00002a19-0000-1000-8000-00805f9b34fb"
BATT_SVC_UUID  = "0000180f-0000-1000-8000-00805f9b34fb"
GATT_MODEL_UUID = "00002a24-0000-1000-8000-00805f9b34fb"
GATT_MFR_UUID   = "00002a29-0000-1000-8000-00805f9b34fb"
GATT_FW_UUID    = "00002a26-0000-1000-8000-00805f9b34fb"
GATT_HW_UUID    = "00002a27-0000-1000-8000-00805f9b34fb"
GATT_SW_UUID    = "00002a28-0000-1000-8000-00805f9b34fb"
GATT_NAME_UUID  = "00002a00-0000-1000-8000-00805f9b34fb"

PATH_LOSS_N    = 2.5   # indoor env exponent (2.0 = free space, 3-4 = heavy walls)
DEFAULT_TX_DBM = -59   # fallback TxPower if not advertised

# ── Manufacturer → Company ────────────────────────────────────────────────────
MFR_ID: Dict[int, str] = {
    0x004C: "Apple",    0x0075: "Samsung",  0x0006: "Microsoft",
    0x0171: "Amazon",   0x0087: "Garmin",   0x01D7: "Google",
    0x0059: "Nordic",   0x000F: "Broadcom", 0x0010: "Zeevo",
    0x0105: "Plantronics", 0x0310: "Jabra", 0x0220: "Bose",
    0x0A8C: "Xiaomi",   0x038F: "Fitbit",  0x0157: "Polar",
    0x0499: "Ruuvi",    0x02F0: "Sony",     0x004E: "LG",
    0x00E0: "Google/Nest", 0x03DA: "Tile",
}

# Apple continuity type → label
APPLE_TYPE: Dict[int, str] = {
    0x01: "iPhone(Locked)", 0x02: "iBeacon",    0x05: "AirDrop",  0x07: "AirPods",
    0x08: "AirPlay",    0x09: "AirPlay2", 0x0A: "AirPrint",
    0x0B: "Watch",      0x0C: "Handoff",  0x0D: "TetheringTarget",
    0x0E: "TetheringSource", 0x0F: "AirPods Pro",
    0x10: "Nearby",     0x12: "FindMy",   0x13: "Handoff",
    0x16: "NearbyAction", 0x1E: "AirPods Max",
    0x27: "AirPods3",   0x20: "WatchSetup",
}

# Apple Nearby (0x10) action byte → device type hint
APPLE_NEARBY_ACTION: Dict[int, str] = {
    0x00: "AppleTV",    0x01: "AppleTV(3rd)",
    0x04: "iPhone",     0x05: "iPad",
    0x06: "iPadPro",    0x07: "iPadMini",
    0x08: "iPhone",     0x09: "iPhone",
    0x0B: "Mac",        0x0C: "iPhone(Hotspot)",
    0x0D: "AppleWatch",
}

# Samsung 0x42 beacon device class byte (offset 4 in mfr data) → label
SAMSUNG_CLASS: Dict[int, str] = {
    0x60: "Galaxy Phone",  0x6E: "Galaxy Phone",
    0x6A: "Galaxy Phone",  0x62: "Galaxy Phone",
    0x20: "Galaxy Watch",  0x28: "Galaxy Watch",
    0x40: "Galaxy Tab",    0x48: "Galaxy Tab",
    0x80: "Galaxy Buds",   0x88: "Galaxy Buds",
    0xC0: "Galaxy SmartTag",
}

# Name substring → device type (fallback for named devices)
NAME_HINTS: Dict[str, str] = {
    "charge":    "Fitbit Tracker",  "versa":   "Fitbit Watch",
    "sense":     "Fitbit Watch",    "inspire":  "Fitbit Tracker",
    "pixel watch":"Pixel Watch",    "galaxy watch": "Galaxy Watch",
    "airpods":   "AirPods",        "beats":    "Beats Headphones",
    "jabra":     "Jabra Headset",  "plantronics": "Headset",
    "sony wh":   "Sony Headphones","sony wf":  "Sony Earbuds",
    "bose":      "Bose Headphones","jbl":      "JBL Speaker",
    "mi band":   "Xiaomi Band",    "amazfit":  "Amazfit Watch",
    "garmin":    "Garmin Device",  "polar":    "Polar HRM",
    "tile":      "Tile Tracker",   "airtag":   "AirTag",
    "ruuvi":     "Ruuvi Sensor",
}

# BLE Appearance → human label (0x1800 GAP appearance values)
APPEARANCE: Dict[int, str] = {
    0x0000: "Unknown",      0x0040: "Phone",        0x0041: "Smartphone",
    0x0080: "Computer",     0x0180: "Watch",        0x0181: "Sports Watch",
    0x00C0: "Clock",        0x0100: "Display",      0x0140: "Remote",
    0x0200: "Eye Glasses",  0x0280: "Tag",          0x02C0: "Keyring",
    0x0300: "Media Player", 0x0340: "Barcode",      0x0380: "Thermometer",
    0x03C0: "Heart Rate",   0x0400: "Blood Pressure",0x0480: "HID",
    0x0481: "Keyboard",     0x0482: "Mouse",        0x0483: "Joystick",
    0x0484: "Gamepad",      0x0485: "Digitizer",    0x0486: "Card Reader",
    0x0487: "Pen",          0x0488: "Barcode Scanner",
    0x0500: "Glucose Meter",0x0540: "Running Sensor",0x0580: "Cycling",
    0x05C0: "Pulse Oximeter",0x0600: "Weight Scale",0x0640: "Outdoor Sports",
    0x0700: "LED Lamp",     0x0C40: "Earphone",     0x0C41: "Headset",
    0x0C42: "Headphones",   0x0C43: "Neck Band",
}

# Service UUID (short 16-bit) → device type hint
SVC_HINT: Dict[int, str] = {
    0x180F: "Battery",      0x1800: "Generic",      0x180A: "Device Info",
    0x1812: "HID",          0x110B: "Audio Sink",   0x110A: "Audio Source",
    0x111E: "Handsfree",    0x1108: "Headset",      0x1101: "Serial",
    0x180D: "Heart Rate",   0x1816: "Cycling Speed",0x1814: "Running Speed",
    0x181C: "User Data",    0x1802: "Alert",        0x1803: "Link Loss",
    0x1819: "Location",     0x1826: "Fitness Machine",
    0x1820: "Internet Gateway", 0x1821: "Indoor Pos",
    0xFD5A: "Samsung",      0xFD77: "Google",       0xFE9F: "Google Fast Pair",
    0xFEAA: "Eddystone",    0xFE95: "Xiaomi",       0xFEBE: "Fitbit",
}

# ── Kalman filter (1D, for RSSI smoothing) ────────────────────────────────────
class KalmanRSSI:
    def __init__(self, R=1.5, Q=0.02):
        self.R = R      # measurement noise
        self.Q = Q      # process noise
        self.P = 1.0
        self.x: Optional[float] = None

    def update(self, z: float) -> float:
        if self.x is None:
            self.x = z; return z
        self.P += self.Q
        K = self.P / (self.P + self.R)
        self.x += K * (z - self.x)
        self.P *= (1 - K)
        return self.x

# ── Device record ──────────────────────────────────────────────────────────────
@dataclass
class DevInfo:
    addr: str
    name: str = "?"
    rssi_raw: float = -999
    rssi_smooth: float = -999
    tx_power: Optional[int] = None
    battery: Optional[int] = None
    battery_src: str = ""      # "gatt" | "adv" | ""
    appearance: Optional[int] = None
    mfr_id: Optional[int] = None
    mfr_data: bytes = b""
    apple_type: Optional[str] = None
    svc_uuids: List[str] = field(default_factory=list)
    svc_data: Dict[str, bytes] = field(default_factory=dict)
    flags: Optional[int] = None
    connectable: bool = False
    device_type: str = "Unknown"
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    seen_count: int = 0
    kalman: KalmanRSSI = field(default_factory=KalmanRSSI)
    battery_tried: bool = False  # avoid re-connecting
    raw_adv_hex: str = ""
    # GATT-discovered fields (from interrogation)
    gatt_model: str = ""
    gatt_mfr: str = ""
    gatt_fw: str = ""
    gatt_hw: str = ""
    gatt_services_found: int = 0

    @property
    def distance_m(self) -> Optional[float]:
        if self.rssi_smooth <= -999:
            return None
        tx = self.tx_power if self.tx_power is not None else DEFAULT_TX_DBM
        ratio = (tx - self.rssi_smooth) / (10 * PATH_LOSS_N)
        return round(10 ** ratio, 2)

    @property
    def age_s(self) -> float:
        return time.time() - self.last_seen

# ── Helper: resolve device type from all clues ────────────────────────────────
def resolve_type(dev: DevInfo) -> str:
    # Sub-type label from Apple or Samsung parser
    if dev.apple_type:
        prefix = "Apple" if dev.mfr_id == 0x004C else "Samsung"
        lbl = dev.apple_type
        return lbl if "/" in lbl else f"{prefix}/{lbl}"
    if dev.appearance and dev.appearance in APPEARANCE and dev.appearance != 0:
        return APPEARANCE[dev.appearance]
    for uuid in dev.svc_uuids:
        try:
            short = int(uuid[4:8], 16)
            if short in SVC_HINT and SVC_HINT[short] not in ("Battery","Generic","Device Info"):
                return SVC_HINT[short]
        except Exception:
            pass
    # Name-based hints (e.g. "Charge 6" -> Fitbit Tracker)
    name_lc = dev.name.lower()
    for key, hint in NAME_HINTS.items():
        if key in name_lc:
            return hint
    if dev.mfr_id == 0x004C:
        return "Apple Device"
    if dev.mfr_id in MFR_ID:
        return MFR_ID[dev.mfr_id] + " Device"
    return "Unknown BLE"

# ── Parse Apple Continuity data ───────────────────────────────────────────────
def parse_apple(data: bytes) -> Tuple[Optional[str], Optional[int]]:
    """Returns (type_label, battery_pct_or_None)"""
    if len(data) < 1:
        return None, None
    t = data[0]
    label = APPLE_TYPE.get(t, f"Apple/0x{t:02X}")
    battery = None

    # AirPods (0x07) / AirPods Pro (0x0F) / AirPods Max (0x1E) / AirPods 3 (0x27)
    if t in (0x07, 0x0F, 0x1E, 0x27) and len(data) >= 14:
        batt_byte = data[12] if len(data) > 12 else 0
        left  = (batt_byte >> 4) & 0x0F
        right = batt_byte & 0x0F
        if left  <= 0x0A: left  = left  * 10
        else: left  = None
        if right <= 0x0A: right = right * 10
        else: right = None
        if left is not None and right is not None:
            battery = max(left, right)
        label = {0x07: "AirPods", 0x0F: "AirPods Pro",
                 0x1E: "AirPods Max", 0x27: "AirPods (3rd gen)"}.get(t, label)

    # Nearby (0x10): decode action byte -> iPhone/iPad/Mac
    elif t == 0x10 and len(data) >= 3:
        action = data[2]
        hint = APPLE_NEARBY_ACTION.get(action & 0x0F) or APPLE_NEARBY_ACTION.get(action)
        label = f"Nearby/{hint}" if hint else "Nearby/iDevice"

    # NearbyAction (0x16): newer iOS format
    elif t == 0x16 and len(data) >= 3:
        action = data[2]
        hint = APPLE_NEARBY_ACTION.get(action & 0x0F) or APPLE_NEARBY_ACTION.get(action)
        label = f"NearbyAction/{hint}" if hint else "NearbyAction/iPhone"

    # FindMy (0x12): status byte
    elif t == 0x12 and len(data) >= 3:
        status = data[2]
        sep = {0x00: "Separated", 0x02: "NearOwner", 0x03: "NearOwner"}.get(status, "")
        label = f"FindMy/{sep}" if sep else "FindMy"

    return label, battery


def parse_samsung(data: bytes) -> Tuple[str, Optional[int]]:
    """Decode Samsung 0x0075 manufacturer data. Returns (device_label, battery_or_None)."""
    if len(data) < 1:
        return "Samsung Device", None
    scenario = data[0]
    if scenario == 0x42 and len(data) >= 5:
        dev_class = data[4]
        label = SAMSUNG_CLASS.get(dev_class, f"Galaxy (cls 0x{dev_class:02X})")
        return label, None
    if scenario == 0x45 and len(data) >= 4:
        batt = data[3] if data[3] <= 100 else None
        return "Galaxy Buds", batt
    if scenario == 0x01:
        return "Galaxy SmartTag", None
    return f"Samsung/0x{scenario:02X}", None

# ── Parse all adv data into a DevInfo ────────────────────────────────────────
def ingest_adv(dev: DevInfo, adv: AdvertisementData):
    dev.last_seen = time.time()
    dev.seen_count += 1
    if adv.local_name and adv.local_name != dev.name:
        dev.name = adv.local_name
    dev.rssi_raw   = adv.rssi
    dev.rssi_smooth = dev.kalman.update(adv.rssi)
    if adv.tx_power is not None and -110 <= adv.tx_power <= 4:
        dev.tx_power = adv.tx_power  # clamp: >4dBm is not real BLE tx power
    dev.connectable = getattr(adv, "connectable", False)
    dev.flags = adv.flags if hasattr(adv, "flags") else None

    # Service UUIDs
    if adv.service_uuids:
        dev.svc_uuids = list(adv.service_uuids)

    # Service data
    if adv.service_data:
        dev.svc_data.update(adv.service_data)
        # Eddystone-TLM may have battery (voltage → %)
        eddy = "0000feaa-0000-1000-8000-00805f9b34fb"
        if eddy in adv.service_data:
            raw = adv.service_data[eddy]
            if len(raw) >= 1 and raw[0] == 0x20 and len(raw) >= 4:
                voltage_mv = struct.unpack(">H", raw[2:4])[0]
                pct = max(0, min(100, round((voltage_mv - 3300) / 9)))
                dev.battery = pct; dev.battery_src = "adv"

    # Manufacturer specific
    if adv.manufacturer_data:
        for mid, mdata in adv.manufacturer_data.items():
            dev.mfr_id   = mid
            dev.mfr_data = mdata
            if mid == 0x004C:  # Apple
                label, batt = parse_apple(mdata)
                dev.apple_type = label
                if batt is not None and dev.battery is None:
                    dev.battery = batt; dev.battery_src = "adv"
            elif mid == 0x0075:  # Samsung
                label, batt = parse_samsung(mdata)
                dev.apple_type = label  # reuse field for sub-label
                if batt is not None and dev.battery is None:
                    dev.battery = batt; dev.battery_src = "adv"

    # Build raw hex dump
    raw_parts = []
    for mid, md in (adv.manufacturer_data or {}).items():
        raw_parts.append(f"MFR[{mid:04X}]:{md.hex()}")
    for suuid, sd in (adv.service_data or {}).items():
        raw_parts.append(f"SVC[{suuid[:8]}]:{sd.hex()}")
    dev.raw_adv_hex = "  ".join(raw_parts) if raw_parts else ""

    dev.device_type = resolve_type(dev)

# ── GATT interrogator (background task) ──────────────────────────────────────
async def interrogate_device(dev: DevInfo):
    """Full GATT interrogation — reads battery, device info, model, firmware."""
    if dev.battery_tried:
        return
    dev.battery_tried = True
    try:
        async with BleakClient(dev.addr, timeout=6.0) as client:
            svc_count = 0
            try:
                svcs = await client.get_services()
                svc_count = len(list(svcs))
                dev.gatt_services_found = svc_count
            except Exception:
                pass

            # Battery level
            if dev.battery is None:
                try:
                    val = await client.read_gatt_char(BATTERY_UUID)
                    dev.battery = val[0]; dev.battery_src = "gatt"
                except Exception:
                    pass

            def _str(b: bytes) -> str:
                return b.decode("utf-8", errors="replace").strip().strip()

            # Device Information Service fields
            for uuid, attr in [
                (GATT_MODEL_UUID, "gatt_model"),
                (GATT_MFR_UUID,   "gatt_mfr"),
                (GATT_FW_UUID,    "gatt_fw"),
                (GATT_HW_UUID,    "gatt_hw"),
            ]:
                try:
                    val = await client.read_gatt_char(uuid)
                    setattr(dev, attr, _str(val))
                except Exception:
                    pass

            # GATT device name (may differ from adv name)
            try:
                val = await client.read_gatt_char(GATT_NAME_UUID)
                gatt_name = _str(val)
                if gatt_name and dev.name in ("?", dev.addr[:8]):
                    dev.name = gatt_name
            except Exception:
                pass

    except Exception:
        pass

# ── Distance string ───────────────────────────────────────────────────────────
def fmt_dist(dev: DevInfo) -> str:
    d = dev.distance_m
    if d is None: return "?"
    if d < 1:     return f"<1 m"
    if d < 10:    return f"{d:.1f} m"
    if d < 100:   return f"{d:.0f} m"
    return f">100 m"

def rssi_bar(rssi: float, width: int = 8) -> str:
    clamped = max(-100, min(-30, rssi))
    ratio = (clamped + 100) / 70
    filled = round(ratio * width)
    bar = "█" * filled + "░" * (width - filled)
    if ratio > 0.6:  col = "green"
    elif ratio > 0.3: col = "yellow"
    else:             col = "red"
    return f"[{col}]{bar}[/{col}]"

def batt_str(dev: DevInfo) -> str:
    if dev.battery is None:
        if dev.connectable and not dev.battery_tried:
            return "[dim]probing…[/dim]"
        if dev.connectable and dev.battery_tried:
            return "[dim]no GATT batt[/dim]"
        return "[dim]no adv batt[/dim]"
    pct = dev.battery
    if pct >= 60:   col = "green"
    elif pct >= 30: col = "yellow"
    else:           col = "red"
    src = f" [dim]({dev.battery_src})[/dim]" if dev.battery_src else ""
    return f"[{col}]{pct}%[/{col}]{src}"

def addr_oui(addr: str) -> str:
    """Very rough OUI lookup from address prefix."""
    prefix = addr.replace(":","").upper()[:6]
    # We don't have a full OUI DB, but flag random addresses
    first_byte = int(prefix[:2], 16)
    if first_byte & 0x02:  # Locally administered = random address
        return "[dim](random)[/dim]"
    return ""

# ── Rich table renderer ───────────────────────────────────────────────────────
def build_table(devices: Dict[str, DevInfo], show_raw: bool, sort_by: str) -> Table:
    # Sort
    devs = list(devices.values())
    if sort_by == "rssi":
        devs.sort(key=lambda d: d.rssi_smooth, reverse=True)
    elif sort_by == "dist":
        devs.sort(key=lambda d: d.distance_m or 9999)
    elif sort_by == "name":
        devs.sort(key=lambda d: d.name)
    elif sort_by == "seen":
        devs.sort(key=lambda d: d.last_seen, reverse=True)

    t = Table(
        box=box.MINIMAL_DOUBLE_HEAD,
        header_style="bold cyan",
        show_lines=True,
        expand=True,
        title=f"[bold cyan]SPECTRE[/bold cyan] — [dim]{len(devs)} device(s) detected[/dim]",
    )
    t.add_column("Name",       style="bold white",  min_width=14, max_width=22)
    t.add_column("Address",    style="cyan",         min_width=17, max_width=22)
    t.add_column("Type",       style="magenta",      min_width=14, max_width=20)
    t.add_column("Signal",     min_width=14)
    t.add_column("Dist",       justify="right",      min_width=6)
    t.add_column("Battery",    min_width=10)
    t.add_column("Vendor",     style="yellow",       min_width=10, max_width=14)
    t.add_column("SVCs",       min_width=6,  max_width=12)
    t.add_column("Seen",       justify="right", min_width=5)
    if show_raw:
        t.add_column("Raw Adv Data", style="dim", min_width=30)

    for d in devs:
        age_col = "white" if d.age_s < 5 else ("yellow" if d.age_s < 15 else "dim")
        name    = d.name if d.name != "?" else f"[dim]{d.addr[:8]}…[/dim]"
        vendor  = MFID_str = MFID = ""
        if d.gatt_model:
            vendor = d.gatt_model[:14]
        elif d.gatt_mfr:
            vendor = d.gatt_mfr[:14]
        elif d.mfr_id is not None:
            vendor = MFR_ID.get(d.mfr_id, f"0x{d.mfr_id:04X}")
        svc_count_n = len(d.svc_uuids)
        if d.gatt_services_found:
            svc_count = f"{svc_count_n}+[green]{d.gatt_services_found}G[/green]"
        else:
            svc_count = str(svc_count_n)
        rssi_txt  = f"{rssi_bar(d.rssi_smooth)} {d.rssi_smooth:.0f}dBm"
        conn_icon = "[green]●[/green]" if d.connectable else "[dim]○[/dim]"

        row = [
            name,
            f"[cyan]{d.addr}[/cyan]\n{addr_oui(d.addr)} {conn_icon}",
            d.device_type,
            rssi_txt,
            fmt_dist(d),
            batt_str(d),
            vendor,
            svc_count,
            f"[{age_col}]{d.seen_count}[/{age_col}]",
        ]
        if show_raw:
            row.append(d.raw_adv_hex[:80] if d.raw_adv_hex else "[dim]—[/dim]")
        t.add_row(*row)
    return t

def build_detail(dev: DevInfo) -> Panel:
    lines = []
    lines.append(f"[bold cyan]Address:[/bold cyan]   {dev.addr}  {addr_oui(dev.addr)}")
    lines.append(f"[bold cyan]Name:[/bold cyan]      {dev.name}")
    lines.append(f"[bold cyan]Type:[/bold cyan]      {dev.device_type}")
    lines.append(f"[bold cyan]Connectable:[/bold cyan] {'Yes' if dev.connectable else 'No'}")
    if dev.mfr_id is not None:
        lines.append(f"[bold cyan]Manufacturer:[/bold cyan] {MFR_ID.get(dev.mfr_id, 'Unknown')} (0x{dev.mfr_id:04X})")
    if dev.mfr_data:
        lines.append(f"[bold cyan]Mfr Data:[/bold cyan]  {dev.mfr_data.hex(' ')}")
    if dev.apple_type:
        lines.append(f"[bold cyan]Apple Type:[/bold cyan] {dev.apple_type}")
    lines.append(f"[bold cyan]RSSI:[/bold cyan]      {dev.rssi_smooth:.1f} dBm  (raw: {dev.rssi_raw:.0f})")
    if dev.tx_power is not None:
        lines.append(f"[bold cyan]TX Power:[/bold cyan]  {dev.tx_power} dBm")
    lines.append(f"[bold cyan]Distance:[/bold cyan]  ~{fmt_dist(dev)}")
    lines.append(f"[bold cyan]Battery:[/bold cyan]   {batt_str(dev)}")
    if dev.flags is not None:
        lines.append(f"[bold cyan]Flags:[/bold cyan]     0b{dev.flags:08b}")
    if dev.appearance is not None:
        lines.append(f"[bold cyan]Appearance:[/bold cyan] {APPEARANCE.get(dev.appearance, f'0x{dev.appearance:04X}')}")
    if dev.svc_uuids:
        lines.append(f"[bold cyan]Service UUIDs:[/bold cyan]")
        for u in dev.svc_uuids:
            short_label = ""
            try:
                short = int(u[4:8], 16)
                short_label = f"  [{SVC_HINT[short]}]" if short in SVC_HINT else ""
            except Exception: pass
            lines.append(f"  [dim]{u}{short_label}[/dim]")
    if dev.svc_data:
        lines.append(f"[bold cyan]Service Data:[/bold cyan]")
        for k, v in dev.svc_data.items():
            lines.append(f"  [dim]{k}: {v.hex(' ')}[/dim]")
    # GATT interrogation results
    if dev.gatt_services_found:
        lines.append(f"[bold green]── GATT Interrogation ──[/bold green]")
    if dev.gatt_mfr:
        lines.append(f"[bold cyan]GATT Manufacturer:[/bold cyan] {dev.gatt_mfr}")
    if dev.gatt_model:
        lines.append(f"[bold cyan]GATT Model:[/bold cyan]        {dev.gatt_model}")
    if dev.gatt_fw:
        lines.append(f"[bold cyan]GATT Firmware:[/bold cyan]     {dev.gatt_fw}")
    if dev.gatt_hw:
        lines.append(f"[bold cyan]GATT Hardware:[/bold cyan]     {dev.gatt_hw}")
    if dev.gatt_services_found:
        lines.append(f"[bold cyan]GATT Services:[/bold cyan]     {dev.gatt_services_found} found")
    if dev.raw_adv_hex:
        lines.append(f"[bold cyan]Raw Adv Hex:[/bold cyan]")
        lines.append(f"  [dim]{dev.raw_adv_hex}[/dim]")
    lines.append(f"[bold cyan]First Seen:[/bold cyan] {time.strftime('%H:%M:%S', time.localtime(dev.first_seen))}")
    lines.append(f"[bold cyan]Packets:[/bold cyan]   {dev.seen_count}")
    return Panel("\n".join(lines), title=f"[bold]{dev.name}[/bold]", border_style="cyan")


import subprocess, threading, re as _re

# ── Classic Bluetooth (BR/EDR) scanner ───────────────────────────────────────
# Runs hcitool inq in a thread; merges results into the shared devices dict.
# Classic BT is a SEPARATE radio mode from BLE — phones are connectable here
# even when their BLE beacons are non-connectable.

_CLASSIC_LOCK = threading.Lock()

def _classic_bt_worker(devices: dict, stop_evt: threading.Event):
    """Runs hcitool inq repeatedly and merges classic BT devices."""
    while not stop_evt.is_set():
        try:
            # hcitool inq: ~10s inquiry, returns address + clock offset + class
            result = subprocess.run(
                ["hcitool", "inq", "--length=8", "--numrsp=20"],
                capture_output=True, text=True, timeout=15
            )
            for line in result.stdout.splitlines():
                # Format: "	XX:XX:XX:XX:XX:XX	clock 0xXXXX	class 0xXXXXXX"
                m = _re.match(r"\s*([0-9A-Fa-f:]{17})", line)
                if not m:
                    continue
                addr = m.group(1).upper()
                with _CLASSIC_LOCK:
                    if addr not in devices:
                        devices[addr] = DevInfo(addr=addr, name="?", device_type="Classic BT")
                    dev = devices[addr]
                    dev.last_seen = time.time()
                    dev.seen_count += 1
                    dev.connectable = True  # classic BT devices are connectable by definition

                    # Parse device class (CoD) for device type
                    cod_m = _re.search(r"class (0x[0-9a-fA-F]+)", line)
                    if cod_m:
                        cod = int(cod_m.group(1), 16)
                        dtype = _cod_to_type(cod)
                        if dtype:
                            dev.device_type = f"Classic/{dtype}"

                    # Try to get name via hcitool name
                    if dev.name == "?":
                        try:
                            nr = subprocess.run(
                                ["hcitool", "name", addr],
                                capture_output=True, text=True, timeout=5
                            )
                            name = nr.stdout.strip()
                            if name and name != "":
                                dev.name = name
                        except Exception:
                            pass

        except subprocess.TimeoutExpired:
            pass
        except FileNotFoundError:
            break   # hcitool not installed
        except Exception:
            pass
        stop_evt.wait(2)  # short pause between inquiries

def _cod_to_type(cod: int) -> str:
    """Convert Bluetooth Class of Device to human-readable string."""
    major = (cod >> 8) & 0x1F
    minor = (cod >> 2) & 0x3F
    mapping = {
        0x01: "Computer",
        0x02: {
            0x01: "Smartphone", 0x02: "Smartphone", 0x03: "Smartphone",
            0x04: "Modem", 0x05: "ISDN",
        }.get(minor, "Phone"),
        0x03: "LAN/AP",
        0x04: {
            0x01: "Headset",   0x02: "Handsfree", 0x06: "Headphones",
            0x07: "Speaker",   0x08: "Microphone",0x09: "Speaker",
            0x0A: "Speaker",   0x0B: "Recorder",  0x0C: "Speaker",
        }.get(minor, "Audio/Video"),
        0x05: {
            0x01: "Joystick", 0x02: "Gamepad", 0x03: "Remote",
            0x04: "Keyboard", 0x05: "Mouse",   0x06: "Keyboard+Mouse",
        }.get(minor, "HID"),
        0x06: "Imaging",
        0x07: "Wearable",
        0x08: "Toy",
        0x09: "Health",
    }
    return mapping.get(major, "")


async def _classic_btinfo_worker(devices: dict, stop_evt: threading.Event):
    """For stable-MAC classic BT devices, try bluetoothctl info to get battery."""
    import asyncio
    while not stop_evt.is_set():
        await asyncio.sleep(8)
        with _CLASSIC_LOCK:
            targets = [
                (addr, dev) for addr, dev in devices.items()
                if dev.connectable
                and dev.battery is None
                and not dev.battery_tried
                and not (int(addr.replace(":","")[:2], 16) & 0x02)  # skip random addrs
            ]
        for addr, dev in targets:
            dev.battery_tried = True
            try:
                r = subprocess.run(
                    ["bluetoothctl", "info", addr],
                    capture_output=True, text=True, timeout=6
                )
                out = r.stdout
                # Look for "Battery Percentage: 0x?? (?? %%)"
                bm = _re.search(r"Battery Percentage.*?([0-9]+)\s*%", out)
                if bm:
                    dev.battery = int(bm.group(1)); dev.battery_src = "classic"
                    continue
                # Also look for Name: if we don't have it
                nm = _re.search(r"Name: (.+)", out)
                if nm and dev.name == "?":
                    dev.name = nm.group(1).strip()
            except Exception:
                pass


# ── Main scanner ──────────────────────────────────────────────────────────────
async def run(args):
    devices: Dict[str, DevInfo] = {}
    battery_tasks: set = set()
    stop_evt = threading.Event()

    def callback(ble_dev: BLEDevice, adv: AdvertisementData):
        addr = ble_dev.address.upper()
        with _CLASSIC_LOCK:
            if addr not in devices:
                devices[addr] = DevInfo(addr=addr)
        ingest_adv(devices[addr], adv)

        # Kick off GATT interrogation on any device
        if not devices[addr].battery_tried and args.battery:
            task = asyncio.ensure_future(interrogate_device(devices[addr]))
            battery_tasks.add(task)
            task.add_done_callback(battery_tasks.discard)

    scanner = BleakScanner(callback, scanning_mode="active")

    try:
        await scanner.start()
    except Exception as e:
        console.print(f"[red]Cannot start scanner: {e}[/red]")
        console.print("[yellow]Try: sudo python3 spectre.py[/yellow]")
        return

    # Classic BT (BR/EDR) scanner thread
    if args.classic:
        t = threading.Thread(target=_classic_bt_worker, args=(devices, stop_evt), daemon=True)
        t.start()
        console.print("[dim]Classic BT (BR/EDR) inquiry active in background…[/dim]")
        if args.battery:
            asyncio.ensure_future(_classic_btinfo_worker(devices, stop_evt))

    console.print("[bold cyan]SPECTRE scanning… Press Ctrl+C to quit.[/bold cyan]\n")

    if args.detail:
        # Detail mode: watch a single address
        target = args.detail.upper()
        console.print(f"[yellow]Watching {target} — waiting for advertisements…[/yellow]")
        with Live(console=console, refresh_per_second=2) as live:
            while True:
                await asyncio.sleep(0.5)
                if target in devices:
                    live.update(build_detail(devices[target]))
    else:
        # Live table mode
        with Live(console=console, refresh_per_second=args.rate) as live:
            while True:
                await asyncio.sleep(1.0 / args.rate)
                # Prune stale entries
                if not args.keep:
                    cutoff = time.time() - args.timeout
                    stale = [a for a, d in devices.items() if d.last_seen < cutoff]
                    for a in stale:
                        del devices[a]
                live.update(build_table(devices, args.raw, args.sort))

# ── Entry point ───────────────────────────────────────────────────────────────
def main():
    p = argparse.ArgumentParser(
        description="SPECTRE — Bluetooth Spectrum Intelligence Scanner",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  sudo python3 spectre.py                     # basic scan
  sudo python3 spectre.py --battery           # also probe battery via GATT
  sudo python3 spectre.py --raw               # show raw advertisement hex
  sudo python3 spectre.py --sort dist         # nearest first
  sudo python3 spectre.py --sort rssi         # strongest signal first
  sudo python3 spectre.py --keep              # never drop stale devices
  sudo python3 spectre.py --detail AA:BB:CC:DD:EE:FF   # inspect one device
  sudo python3 spectre.py --timeout 60        # drop devices unseen for 60s
""")
    p.add_argument("--battery",  action="store_true",
                   help="Probe battery level via GATT connection (slower, needs connectable device)")
    p.add_argument("--raw",      action="store_true",
                   help="Show raw advertisement hex in table")
    p.add_argument("--sort",     choices=["rssi","dist","name","seen"], default="rssi",
                   help="Sort column (default: rssi)")
    p.add_argument("--timeout",  type=float, default=30,
                   help="Seconds before dropping unseen devices (default: 30)")
    p.add_argument("--keep",     action="store_true",
                   help="Never drop stale devices from table")
    p.add_argument("--rate",     type=float, default=2,
                   help="Refresh rate Hz (default: 2)")
    p.add_argument("--detail",   metavar="ADDR",
                   help="Watch a single BT address in detail view (e.g. AA:BB:CC:DD:EE:FF)")
    p.add_argument("--classic",  action="store_true",
                   help="Also scan Classic BT via hcitool (finds phones/speakers not visible over BLE)")
    args = p.parse_args()

    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        console.print("\n[bold red]SPECTRE terminated.[/bold red]")

if __name__ == "__main__":
    main()
