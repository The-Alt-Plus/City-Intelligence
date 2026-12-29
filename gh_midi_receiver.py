#! python 3
"""
Cross-Platform Multi-Channel MIDI Receiver for Grasshopper (Windows + macOS)
Captures CC 20, 21, 22, 23 from Ableton Live via loopMIDI (Windows) or IAC Driver (macOS).
"""
import sys
import ctypes
import Grasshopper as gh

if "midi_open" not in globals():
    midi_open = False
if "cc_state" not in globals():
    cc_state = {20: 0.0, 21: 0.0, 22: 0.0, 23: 0.0}


def _expire_cb(d):
    ghenv.Component.ExpireSolution(False)


def _update_cc(status, controller, val):
    global cc_state
    if (status & 0xF0) == 0xB0 and controller in cc_state:
        norm = val / 127.0
        if abs(norm - cc_state[controller]) > 0.005:
            cc_state[controller] = norm
            doc = ghenv.Component.OnPingDocument()
            if doc is not None:
                doc.ScheduleSolution(1, gh.Kernel.GH_Document.GH_ScheduleDelegate(_expire_cb))


if sys.platform == "win32":
    from ctypes import wintypes

    if "h_midi_in" not in globals():
        h_midi_in = wintypes.HMIDIIN() if hasattr(wintypes, "HMIDIIN") else ctypes.c_void_p()

    winmm = ctypes.windll.winmm
    CALLBACK_FUNCTION = 0x00030000
    MIM_DATA = 0x3C3

    MIDIINPROC = ctypes.WINFUNCTYPE(
        None, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
    )

    def _win_callback(hMidi, wMsg, dwInst, dwParam1, dwParam2):
        if wMsg == MIM_DATA:
            status = dwParam1 & 0xFF
            controller = (dwParam1 >> 8) & 0xFF
            val = (dwParam1 >> 16) & 0xFF
            _update_cc(status, controller, val)

    if "cb_ref" not in globals():
        cb_ref = MIDIINPROC(_win_callback)

    if ("Reset" in globals() and Reset) and midi_open:
        winmm.midiInStop(h_midi_in)
        winmm.midiInClose(h_midi_in)
        midi_open = False

    if not midi_open:
        num_devs = winmm.midiInGetNumDevs()
        target_id = -1

        class MIDIINCAPS(ctypes.Structure):
            _fields_ = [
                ("wMid", wintypes.WORD),
                ("wPid", wintypes.WORD),
                ("vDriverVersion", wintypes.DWORD),
                ("szPname", ctypes.c_char * 32),
                ("dwSupport", wintypes.DWORD),
            ]

        caps = MIDIINCAPS()
        for i in range(num_devs):
            winmm.midiInGetDevCapsA(i, ctypes.byref(caps), ctypes.sizeof(caps))
            name = caps.szPname.decode("ascii", errors="ignore")
            if "AbletonToGH" in name or "loopMIDI" in name:
                target_id = i
                break

        if target_id != -1:
            if winmm.midiInOpen(ctypes.byref(h_midi_in), target_id, cb_ref, 0, CALLBACK_FUNCTION) == 0:
                winmm.midiInStart(h_midi_in)
                midi_open = True

elif sys.platform == "darwin":
    _cm = ctypes.CDLL("/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI")
    _cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

    _cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    _cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    _cf.CFStringGetCString.restype = ctypes.c_bool
    _cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
    _cf.CFRelease.argtypes = [ctypes.c_void_p]

    _cm.MIDIClientCreate.restype = ctypes.c_int32
    _cm.MIDIClientCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    _cm.MIDIInputPortCreate.restype = ctypes.c_int32
    _cm.MIDIInputPortCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    _cm.MIDIGetNumberOfSources.restype = ctypes.c_ulong
    _cm.MIDIGetSource.restype = ctypes.c_uint32
    _cm.MIDIGetSource.argtypes = [ctypes.c_ulong]
    _cm.MIDIPortConnectSource.restype = ctypes.c_int32
    _cm.MIDIPortConnectSource.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    _cm.MIDIPortDisconnectSource.restype = ctypes.c_int32
    _cm.MIDIPortDisconnectSource.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    _cm.MIDIObjectGetStringProperty.restype = ctypes.c_int32
    _cm.MIDIObjectGetStringProperty.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]

    kCFStringEncodingUTF8 = 0x08000100
    MIDIREADPROC = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

    def _cfstr(s):
        return _cf.CFStringCreateWithCString(None, s.encode("utf-8"), kCFStringEncodingUTF8)

    def _get_source_name(src):
        prop = _cfstr("displayName")
        out_str = ctypes.c_void_p()
        name = ""
        if _cm.MIDIObjectGetStringProperty(src, prop, ctypes.byref(out_str)) == 0 and out_str.value:
            buf = ctypes.create_string_buffer(256)
            if _cf.CFStringGetCString(out_str.value, buf, 256, kCFStringEncodingUTF8):
                name = buf.value.decode("utf-8", errors="ignore")
            _cf.CFRelease(out_str.value)
        _cf.CFRelease(prop)
        return name

    def _mac_callback(pkt_list_ptr, read_proc_ref, src_conn_ref):
        if not pkt_list_ptr:
            return
        num_pkts = ctypes.c_uint32.from_address(pkt_list_ptr).value
        offset = 4
        for _ in range(num_pkts):
            length = ctypes.c_uint16.from_address(pkt_list_ptr + offset + 8).value
            data_ptr = pkt_list_ptr + offset + 10
            i = 0
            while i + 2 < length:
                status = ctypes.c_uint8.from_address(data_ptr + i).value
                if (status & 0xF0) == 0xB0:
                    ctrl = ctypes.c_uint8.from_address(data_ptr + i + 1).value
                    val = ctypes.c_uint8.from_address(data_ptr + i + 2).value
                    _update_cc(status, ctrl, val)
                    i += 3
                else:
                    i += 1
            offset = (offset + 10 + length + 3) & ~3

    if "mac_cb_ref" not in globals():
        mac_cb_ref = MIDIREADPROC(_mac_callback)
    if "mac_client" not in globals():
        mac_client = ctypes.c_uint32(0)
    if "mac_port" not in globals():
        mac_port = ctypes.c_uint32(0)
    if "mac_sources" not in globals():
        mac_sources = []

    if ("Reset" in globals() and Reset) and midi_open:
        for s in mac_sources:
            _cm.MIDIPortDisconnectSource(mac_port.value, s)
        mac_sources = []
        midi_open = False

    if not midi_open:
        if mac_client.value == 0:
            cname = _cfstr("GH_MIDI_Client")
            _cm.MIDIClientCreate(cname, None, None, ctypes.byref(mac_client))
            _cf.CFRelease(cname)
        if mac_client.value != 0 and mac_port.value == 0:
            pname = _cfstr("GH_MIDI_In")
            _cm.MIDIInputPortCreate(mac_client.value, pname, mac_cb_ref, None, ctypes.byref(mac_port))
            _cf.CFRelease(pname)
        if mac_port.value != 0:
            n_src = _cm.MIDIGetNumberOfSources()
            chosen = []
            for idx in range(n_src):
                src = _cm.MIDIGetSource(idx)
                sname = _get_source_name(src)
                if "AbletonToGH" in sname or "IAC" in sname or "loopMIDI" in sname:
                    chosen.append(src)
            if not chosen and n_src > 0:
                chosen = [_cm.MIDIGetSource(0)]
            for src in chosen:
                if _cm.MIDIPortConnectSource(mac_port.value, src, None) == 0:
                    mac_sources.append(src)
            midi_open = len(mac_sources) > 0

Ch1 = cc_state.get(20, 0.0)
Ch2 = cc_state.get(21, 0.0)
Ch3 = cc_state.get(22, 0.0)
Ch4 = cc_state.get(23, 0.0)
