# -*- coding: utf-8 -*-
"""飘带插件 · 纯净外部持久化、预设与姿态库序列化叶子模块。"""

import json
from pathlib import Path

from .mw_theme import _resolve_max_docs_plugin_dir, atomic_write_json

_PREFS_PATH = Path(__file__).resolve().parent / "user_prefs.json"

BUILTIN_FOLLOW_PRESETS = [
    ("标准飘带 (默认)", {
        "sm_spring": 0.35, "sm_xspring": 0.32, "sm_scale_motion": 1.00, "sm_subs": 2,
        "delay": 1.65, "weight": 0.85, "stiff": 0.48, "damp": 0.66,
        "tip": 1.32, "grav": 0.06, "stagger": 0.08, "ramp": 5.0, "end_ramp": 12.0,
        "z_amp": 0.92, "z_trans": 0.72,
        "spring": True, "loop": False, "root": False,
    }),
    ("丝绸长发 (柔顺大拖尾)", {
        "sm_spring": 0.20, "sm_xspring": 0.22, "sm_scale_motion": 1.15, "sm_subs": 3,
        "delay": 2.95, "weight": 0.94, "stiff": 0.28, "damp": 0.56,
        "tip": 1.68, "grav": 0.12, "stagger": 0.20, "ramp": 6.0, "end_ramp": 14.0,
        "z_amp": 1.12, "z_trans": 0.55,
        "spring": True, "loop": False, "root": False,
    }),
    ("硬质饰带 / 盔甲挂件", {
        "sm_spring": 0.62, "sm_xspring": 0.65, "sm_scale_motion": 0.80, "sm_subs": 2,
        "delay": 0.75, "weight": 0.62, "stiff": 0.78, "damp": 0.84,
        "tip": 1.06, "grav": 0.26, "stagger": 0.0, "ramp": 3.0, "end_ramp": 8.0,
        "z_amp": 0.58, "z_trans": 0.82,
        "spring": True, "loop": False, "root": False,
    }),
    ("水下 / 失重飘浮", {
        "sm_spring": 0.14, "sm_xspring": 0.18, "sm_scale_motion": 1.25, "sm_subs": 2,
        "delay": 4.20, "weight": 0.95, "stiff": 0.20, "damp": 0.85,
        "tip": 1.78, "grav": -0.28, "stagger": 0.30, "ramp": 7.0, "end_ramp": 16.0,
        "z_amp": 1.25, "z_trans": 0.42,
        "spring": False, "loop": False, "root": False,
    }),
    ("走跑循环 (无缝衔接)", {
        "sm_spring": 0.36, "sm_xspring": 0.35, "sm_scale_motion": 0.95, "sm_subs": 2,
        "delay": 1.85, "weight": 0.82, "stiff": 0.52, "damp": 0.68,
        "tip": 1.36, "grav": 0.10, "stagger": 0.14, "ramp": 4.0, "end_ramp": 10.0,
        "z_amp": 0.85, "z_trans": 0.65,
        "spring": True, "loop": True, "root": False,
    }),
    ("战斗挥砍 (跟手利落)", {
        "sm_spring": 0.48, "sm_xspring": 0.45, "sm_scale_motion": 1.05, "sm_subs": 3,
        "delay": 1.10, "weight": 0.84, "stiff": 0.68, "damp": 0.76,
        "tip": 1.26, "grav": 0.04, "stagger": 0.10, "ramp": 3.0, "end_ramp": 8.0,
        "z_amp": 0.88, "z_trans": 0.78,
        "spring": True, "loop": False, "root": False,
    }),
    ("受击 / 落地反冲", {
        "sm_spring": 0.26, "sm_xspring": 0.28, "sm_scale_motion": 1.20, "sm_subs": 3,
        "delay": 2.25, "weight": 0.92, "stiff": 0.42, "damp": 0.52,
        "tip": 1.56, "grav": 0.16, "stagger": 0.16, "ramp": 4.0, "end_ramp": 12.0,
        "z_amp": 1.05, "z_trans": 0.68,
        "spring": True, "loop": False, "root": False,
    }),
    ("裙摆防穿 (贴身稳重)", {
        "sm_spring": 0.44, "sm_xspring": 0.50, "sm_scale_motion": 0.85, "sm_subs": 3,
        "delay": 1.25, "weight": 0.72, "stiff": 0.62, "damp": 0.80,
        "tip": 1.14, "grav": 0.24, "stagger": 0.06, "ramp": 4.0, "end_ramp": 10.0,
        "z_amp": 0.62, "z_trans": 0.74,
        "spring": True, "loop": False, "root": False,
    }),
    ("呼吸待机 (轻柔微动)", {
        "sm_spring": 0.30, "sm_xspring": 0.40, "sm_scale_motion": 0.75, "sm_subs": 2,
        "delay": 2.10, "weight": 0.50, "stiff": 0.50, "damp": 0.78,
        "tip": 1.12, "grav": 0.08, "stagger": 0.10, "ramp": 6.0, "end_ramp": 14.0,
        "z_amp": 0.78, "z_trans": 0.50,
        "spring": True, "loop": True, "root": False,
    }),
]


def _load_user_prefs():
    try:
        if _PREFS_PATH.is_file():
            data = json.loads(_PREFS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    try:
        portable_path = _resolve_max_docs_preset_path().parent / "user_prefs_portable.json"
        if portable_path.is_file():
            data = json.loads(portable_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_user_prefs(data):
    try:
        atomic_write_json(_PREFS_PATH, data)
    except Exception:
        pass


def _resolve_max_docs_preset_path():
    """定位当前 3ds Max 文档目录下的自定义预设 JSON 路径（重装插件不丢失）。"""
    return _resolve_max_docs_plugin_dir() / "follow_presets.json"


def _load_custom_presets_from_docs(legacy_prefs=None):
    target = _resolve_max_docs_preset_path()
    presets = {}
    try:
        if target.is_file():
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if isinstance(raw.get("presets"), dict):
                    presets = dict(raw["presets"])
                else:
                    presets = {k: v for k, v in raw.items() if isinstance(v, dict)}
    except Exception:
        pass

    if isinstance(legacy_prefs, dict):
        old_p = legacy_prefs.get("custom_follow_presets")
        if isinstance(old_p, dict) and old_p:
            merged = dict(old_p)
            merged.update(presets)
            if merged != presets:
                presets = merged
                _save_custom_presets_to_docs(presets)

    return presets


def _save_custom_presets_to_docs(presets):
    target = _resolve_max_docs_preset_path()
    try:
        payload = {
            "version": 1,
            "presets": dict(presets or {}),
        }
        atomic_write_json(target, payload)
        return True
    except Exception:
        return False


def _resolve_max_docs_layer_queues_path():
    """定位当前 3ds Max 文档目录下的多层衣摆队列方案 JSON 路径（跨镜头、跨重装持久保留）。"""
    return _resolve_max_docs_preset_path().parent / "layer_queues.json"


def _load_layer_queue_plans_from_docs():
    target = _resolve_max_docs_layer_queues_path()
    try:
        if target.is_file():
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): v for k, v in raw.items() if isinstance(v, list)}
    except Exception:
        pass
    return {}


def _save_layer_queue_plans_to_docs(plans_dict):
    target = _resolve_max_docs_layer_queues_path()
    try:
        atomic_write_json(target, plans_dict)
        return True
    except Exception:
        return False


def _resolve_max_docs_pose_slots_path():
    return _resolve_max_docs_preset_path().parent / "pose_slots.json"


def _resolve_max_docs_pose_thumbs_dir():
    return _resolve_max_docs_preset_path().parent / "pose_thumbs"


def _index_to_slot_label(idx):
    n = int(idx)
    if n < 0:
        n = 0
    chars = []
    while True:
        chars.append(chr(ord("A") + (n % 26)))
        n = (n // 26) - 1
        if n < 0:
            break
    return "".join(reversed(chars))


def _next_incremental_slot_id(slots):
    used = set()
    for k, v in (slots or {}).items():
        if v and isinstance(v, dict) and v.get("items"):
            used.add(str(k))
    i = 0
    while True:
        cand = _index_to_slot_label(i)
        if cand not in used:
            return cand
        i += 1


def _ser_item_list(raw_items):
    ser = []
    for it in (raw_items or []):
        if not isinstance(it, dict):
            continue
        ser.append({
            "name": str(it.get("name", "")),
            "handle": it.get("handle"),
            "is_biped": bool(it.get("is_biped", False)),
            "world_rot": [list(r) for r in (it.get("world_rot") or [])],
            "world_pos": list(it.get("world_pos") or (0.0, 0.0, 0.0)),
            "world_scale": list(it.get("world_scale") or (1.0, 1.0, 1.0)),
            "local_rot": [list(r) for r in (it.get("local_rot") or [])],
            "local_pos": list(it.get("local_pos") or (0.0, 0.0, 0.0)),
            "bip_quat": None,
        })
    return ser


def _deser_item_list(raw_items):
    items = []
    for it in (raw_items or []):
        if not isinstance(it, dict):
            continue
        w_rot = tuple(tuple(float(v) for v in row) for row in (it.get("world_rot") or ()))
        l_rot = tuple(tuple(float(v) for v in row) for row in (it.get("local_rot") or ()))
        w_pos = tuple(float(v) for v in (it.get("world_pos") or (0.0, 0.0, 0.0)))[:3]
        w_sc = tuple(float(v) for v in (it.get("world_scale") or (1.0, 1.0, 1.0)))[:3]
        l_pos = tuple(float(v) for v in (it.get("local_pos") or (0.0, 0.0, 0.0)))[:3]
        if len(w_rot) == 3 and len(l_rot) == 3:
            items.append({
                "name": str(it.get("name", "")),
                "handle": it.get("handle"),
                "is_biped": bool(it.get("is_biped", False)),
                "world_rot": w_rot,
                "world_pos": w_pos,
                "world_scale": w_sc,
                "local_rot": l_rot,
                "local_pos": l_pos,
                "bip_quat": None,
            })
    return items


def _serialize_single_snap(snap):
    if not snap or not isinstance(snap, dict):
        return None
    ser_items = _ser_item_list(snap.get("items"))
    if not ser_items:
        return None
    kind = str(snap.get("kind") or ("anim" if (snap.get("frames") or snap.get("tracks")) else "pose"))
    out = {
        "kind": kind,
        "frame": int(snap.get("frame", 0)),
        "count": len(ser_items),
        "items": ser_items,
    }
    if kind == "anim":
        k_mode = str(snap.get("key_mode") or ("original" if snap.get("tracks") else "frame"))
        out["key_mode"] = k_mode
        out["start_frame"] = float(snap.get("start_frame", out["frame"]))
        out["end_frame"] = float(snap.get("end_frame", out["frame"]))
        out["step"] = float(snap.get("step", 1.0))
        if k_mode == "original" and isinstance(snap.get("tracks"), list):
            ser_tracks = []
            tot_k = 0
            for tr in snap["tracks"]:
                if not isinstance(tr, dict):
                    continue
                s_keys = []
                for ke in (tr.get("keys") or []):
                    if not isinstance(ke, dict):
                        continue
                    s_list = _ser_item_list([ke])
                    if s_list:
                        sk = s_list[0]
                        sk["offset"] = float(ke.get("offset", 0.0))
                        if isinstance(ke.get("tangents"), dict) and ke["tangents"]:
                            sk["tangents"] = {
                                str(tk): [str(tv[0]), str(tv[1])]
                                for tk, tv in ke["tangents"].items()
                                if isinstance(tv, (list, tuple)) and len(tv) == 2
                            }
                        s_keys.append(sk)
                        tot_k += 1
                if s_keys:
                    ser_tracks.append({
                        "name": str(tr.get("name", "")),
                        "handle": tr.get("handle"),
                        "is_biped": bool(tr.get("is_biped", False)),
                        "keys": s_keys,
                    })
            if ser_tracks:
                out["tracks"] = ser_tracks
                out["frame_count"] = int(snap.get("frame_count", len(ser_tracks)))
                out["total_keys"] = tot_k
        elif isinstance(snap.get("frames"), list):
            ser_frames = []
            for fe in snap["frames"]:
                if isinstance(fe, dict):
                    fi = _ser_item_list(fe.get("items"))
                    if fi:
                        ser_frames.append({"offset": float(fe.get("offset", 0.0)), "items": fi})
            if ser_frames:
                out["frames"] = ser_frames
                out["frame_count"] = len(ser_frames)
    if "label" in snap:
        out["label"] = str(snap.get("label", ""))
    if "timestamp" in snap:
        out["timestamp"] = str(snap.get("timestamp", ""))
    if snap.get("thumb_file"):
        out["thumb_file"] = str(snap.get("thumb_file"))
    return out


def _deserialize_single_snap(snap):
    if not isinstance(snap, dict):
        return None
    items = _deser_item_list(snap.get("items"))
    if not items:
        return None
    kind = str(snap.get("kind") or ("anim" if (snap.get("frames") or snap.get("tracks")) else "pose"))
    out = {
        "kind": kind,
        "frame": int(snap.get("frame", 0)),
        "count": len(items),
        "items": items,
    }
    if kind == "anim":
        k_mode = str(snap.get("key_mode") or ("original" if snap.get("tracks") else "frame"))
        out["key_mode"] = k_mode
        out["start_frame"] = float(snap.get("start_frame", out["frame"]))
        out["end_frame"] = float(snap.get("end_frame", out["frame"]))
        out["step"] = float(snap.get("step", 1.0))
        if k_mode == "original" and isinstance(snap.get("tracks"), list):
            deser_tracks = []
            tot_k = 0
            for tr in snap["tracks"]:
                if not isinstance(tr, dict):
                    continue
                d_keys = []
                for ke in (tr.get("keys") or []):
                    if not isinstance(ke, dict):
                        continue
                    d_list = _deser_item_list([ke])
                    if d_list:
                        dk = d_list[0]
                        dk["offset"] = float(ke.get("offset", 0.0))
                        if isinstance(ke.get("tangents"), dict) and ke["tangents"]:
                            dk["tangents"] = {
                                str(tk): (str(tv[0]), str(tv[1]))
                                for tk, tv in ke["tangents"].items()
                                if isinstance(tv, (list, tuple)) and len(tv) == 2
                            }
                        d_keys.append(dk)
                        tot_k += 1
                if d_keys:
                    deser_tracks.append({
                        "name": str(tr.get("name", "")),
                        "handle": tr.get("handle"),
                        "is_biped": bool(tr.get("is_biped", False)),
                        "keys": d_keys,
                    })
            if deser_tracks:
                out["tracks"] = deser_tracks
                out["frame_count"] = int(snap.get("frame_count", len(deser_tracks)))
                out["total_keys"] = tot_k
            else:
                out["kind"] = "pose"
        elif isinstance(snap.get("frames"), list):
            deser_frames = []
            for fe in snap["frames"]:
                if isinstance(fe, dict):
                    fi = _deser_item_list(fe.get("items"))
                    if fi:
                        deser_frames.append({"offset": float(fe.get("offset", 0.0)), "items": fi})
            if deser_frames:
                out["frames"] = deser_frames
                out["frame_count"] = len(deser_frames)
            else:
                out["kind"] = "pose"
        else:
            out["kind"] = "pose"
    if "label" in snap:
        out["label"] = str(snap.get("label", ""))
    if "timestamp" in snap:
        out["timestamp"] = str(snap.get("timestamp", ""))
    if snap.get("thumb_file"):
        _raw_tf = str(snap.get("thumb_file")).strip()
        if (
            _raw_tf
            and "/" not in _raw_tf and "\\" not in _raw_tf and ".." not in _raw_tf and ":" not in _raw_tf
            and "\x00" not in _raw_tf
            and not any(ch in _raw_tf for ch in ('*', '?', '"', '<', '>', '|'))
            and not any(ord(ch) < 32 for ch in _raw_tf)
            and Path(_raw_tf).name == _raw_tf
            and _raw_tf not in (".", "..")
        ):
            out["thumb_file"] = _raw_tf
    return out


def _serialize_pose_slots(slots):
    out = {}
    for sid, snap in (slots or {}).items():
        s = _serialize_single_snap(snap)
        if s is not None:
            out[str(sid)] = s
    return out


def _serialize_slot_snapshots(slot_snapshots):
    out = {}
    for sid, snap_list in (slot_snapshots or {}).items():
        if not isinstance(snap_list, list):
            continue
        ser_list = []
        for s in snap_list:
            ss = _serialize_single_snap(s)
            if ss is not None:
                ser_list.append(ss)
        out[str(sid)] = ser_list
    return out


def _deserialize_pose_slots(raw_data):
    base = {}
    if not isinstance(raw_data, dict):
        return base
    raw_slots = raw_data.get("slots") if isinstance(raw_data.get("slots"), dict) else raw_data
    for sid, snap in raw_slots.items():
        d = _deserialize_single_snap(snap)
        if d is not None:
            base[str(sid)] = d
    return base


def _deserialize_slot_snapshots(raw_data):
    out = {}
    if not isinstance(raw_data, dict):
        return out
    raw_snaps = raw_data.get("slot_snapshots")
    if not isinstance(raw_snaps, dict):
        return out
    for sid, snap_list in raw_snaps.items():
        if not isinstance(snap_list, list):
            continue
        items = []
        for s in snap_list:
            d = _deserialize_single_snap(s)
            if d is not None:
                items.append(d)
        out[str(sid)] = items
    return out


def _get_pose_slots_file_sig():
    path = _resolve_max_docs_pose_slots_path()
    try:
        if path.is_file():
            st = path.stat()
            return (int(st.st_mtime_ns), int(st.st_size))
    except Exception:
        pass
    return None


def _load_pose_slots_and_snapshots_from_docs():
    path = _resolve_max_docs_pose_slots_path()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            return _deserialize_pose_slots(data), _deserialize_slot_snapshots(data)
    except Exception:
        pass
    return {}, {}


def _save_pose_slots_to_docs(slots, slot_snapshots=None):
    path = _resolve_max_docs_pose_slots_path()
    try:
        payload = {
            "version": 2,
            "slots": _serialize_pose_slots(slots),
            "slot_snapshots": _serialize_slot_snapshots(slot_snapshots or {}),
        }
        atomic_write_json(path, payload)
        return True
    except Exception:
        return False
