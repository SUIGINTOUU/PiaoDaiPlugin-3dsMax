# -*- coding: utf-8 -*-
"""piaodai_max.native_bridge - C++17 极速核 ctypes 桥接层（v2.6.2：常驻线程池 + 逐节柔顺锚点引导 + 多层布面软气垫 + 原地 BVH Refit + 无缝降级）。"""

import ctypes
import hashlib
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path

_c_d = ctypes.c_double
_c_i = ctypes.c_int
_c_u8 = ctypes.c_uint8
_c_vp = ctypes.c_void_p
_c_dp = ctypes.POINTER(_c_d)
_c_ip = ctypes.POINTER(_c_i)
_c_u8p = ctypes.POINTER(_c_u8)

_LIB = None
_LIB_PATH = ""
_LIB_LOADED_ONCE = False
_DLL_DIR_HANDLES = []


def _candidate_lib_paths(extra_dirs=None):
    here = Path(__file__).resolve().parent
    names = ["piaodai_core.dll"] if sys.platform.startswith("win") else ["libpiaodai_core.so", "piaodai_core.so"]
    dirs = [here / "native", here]
    if extra_dirs:
        for d in extra_dirs:
            dirs.append(Path(d))
    out = []
    for d in dirs:
        for nm in names:
            p = d / nm
            if p.is_file():
                out.append(p)
    return out


def _bind_signatures(lib):
    lib.pd_core_version.argtypes = []
    lib.pd_core_version.restype = _c_i
    if hasattr(lib, "pd_set_max_threads"):
        lib.pd_set_max_threads.argtypes = [_c_i]
        lib.pd_set_max_threads.restype = None
    if hasattr(lib, "pd_get_thread_count"):
        lib.pd_get_thread_count.argtypes = []
        lib.pd_get_thread_count.restype = _c_i
    lib.pd_scene_create.argtypes = []
    lib.pd_scene_create.restype = _c_vp
    lib.pd_scene_destroy.argtypes = [_c_vp]
    lib.pd_scene_destroy.restype = None
    lib.pd_scene_clear.argtypes = [_c_vp]
    lib.pd_scene_clear.restype = None
    lib.pd_scene_clear_memory.argtypes = [_c_vp]
    lib.pd_scene_clear_memory.restype = None
    lib.pd_scene_set_rest_clearance.argtypes = [_c_vp, _c_i, _c_i, _c_d]
    lib.pd_scene_set_rest_clearance.restype = None
    lib.pd_scene_set_self_rest_dist.argtypes = [_c_vp, _c_i, _c_i, _c_i, _c_i, _c_d]
    lib.pd_scene_set_self_rest_dist.restype = None
    lib.pd_scene_set_collider_ext.argtypes = [_c_vp, _c_i, _c_i, _c_d, _c_i]
    lib.pd_scene_set_collider_ext.restype = None
    if hasattr(lib, "pd_scene_set_collider_cloth_layer"):
        lib.pd_scene_set_collider_cloth_layer.argtypes = [_c_vp, _c_i, _c_i]
        lib.pd_scene_set_collider_cloth_layer.restype = None

    lib.pd_scene_add_sphere.argtypes = [_c_vp, _c_i, _c_d, _c_d, _c_d, _c_d, _c_d, _c_i, _c_d]
    lib.pd_scene_add_sphere.restype = _c_i
    lib.pd_scene_add_capsule.argtypes = [_c_vp, _c_i, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_i, _c_d]
    lib.pd_scene_add_capsule.restype = _c_i
    lib.pd_scene_add_tapered_capsule.argtypes = [_c_vp, _c_i, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_i, _c_d, _c_i, _c_d]
    lib.pd_scene_add_tapered_capsule.restype = _c_i
    lib.pd_scene_add_ellipsoid.argtypes = [_c_vp, _c_i, _c_d, _c_d, _c_d, _c_dp, _c_d, _c_d, _c_d, _c_d, _c_i, _c_d]
    lib.pd_scene_add_ellipsoid.restype = _c_i
    lib.pd_scene_add_obb.argtypes = [_c_vp, _c_i, _c_d, _c_d, _c_d, _c_dp, _c_d, _c_d, _c_d, _c_d, _c_i, _c_d]
    lib.pd_scene_add_obb.restype = _c_i
    lib.pd_scene_add_arc_shell.argtypes = [_c_vp, _c_i, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_d, _c_dp, _c_d, _c_i, _c_d, _c_i, _c_d]
    lib.pd_scene_add_arc_shell.restype = _c_i
    lib.pd_scene_add_plane.argtypes = [_c_vp, _c_i, _c_d, _c_d, _c_d, _c_dp, _c_d, _c_d, _c_i, _c_d, _c_i, _c_d]
    lib.pd_scene_add_plane.restype = _c_i
    lib.pd_scene_add_tri_mesh.argtypes = [
        _c_vp, _c_i, _c_dp, _c_i, _c_dp, _c_ip, _c_i, _c_u8p, _c_dp, _c_dp,
        _c_d, _c_d, _c_i, _c_i, _c_d, _c_i, _c_d
    ]
    lib.pd_scene_add_tri_mesh.restype = _c_i
    lib.pd_scene_update_mesh_verts_refit.argtypes = [_c_vp, _c_i, _c_dp, _c_i, _c_dp]
    lib.pd_scene_update_mesh_verts_refit.restype = _c_i
    if hasattr(lib, "pd_scene_update_mesh_pair_refit"):
        lib.pd_scene_update_mesh_pair_refit.argtypes = [_c_vp, _c_i, _c_dp, _c_i, _c_dp, _c_dp, _c_dp, _c_d]
        lib.pd_scene_update_mesh_pair_refit.restype = _c_i
    if hasattr(lib, "pd_scene_update_analytic_geom"):
        lib.pd_scene_update_analytic_geom.argtypes = [_c_vp, _c_i, _c_dp, _c_i]
        lib.pd_scene_update_analytic_geom.restype = _c_i
    lib.pd_scene_set_mesh_interp_t.argtypes = [_c_vp, _c_i, _c_d]
    lib.pd_scene_set_mesh_interp_t.restype = None

    lib.pd_resolve_point_soft.argtypes = [
        _c_vp, _c_dp, _c_i, _c_d, _c_d, _c_d, _c_d, _c_i, _c_i, _c_i, _c_d, _c_d, _c_i,
        _c_dp, _c_dp, _c_ip, _c_dp, _c_ip, _c_dp
    ]
    lib.pd_resolve_point_soft.restype = None
    lib.pd_resolve_points_batch.argtypes = [
        _c_vp, _c_i, _c_dp, _c_i, _c_d, _c_d, _c_d, _c_d, _c_ip, _c_i, _c_i, _c_d, _c_d, _c_i, _c_dp, _c_dp
    ]
    lib.pd_resolve_points_batch.restype = None
    if hasattr(lib, "pd_resolve_points_batch_v2"):
        lib.pd_resolve_points_batch_v2.argtypes = [
            _c_vp, _c_i, _c_dp, _c_dp, _c_i, _c_d, _c_d, _c_d, _c_ip, _c_i, _c_i, _c_d, _c_d, _c_i, _c_dp, _c_dp
        ]
        lib.pd_resolve_points_batch_v2.restype = None
    lib.pd_resolve_segment_ex.argtypes = [
        _c_vp, _c_dp, _c_dp, _c_d, _c_dp, _c_i, _c_d, _c_d, _c_d, _c_dp, _c_d, _c_i, _c_d, _c_i, _c_dp,
        _c_i, _c_i, _c_d, _c_d, _c_i, _c_dp, _c_dp, _c_ip, _c_dp
    ]
    lib.pd_resolve_segment_ex.restype = None
    lib.pd_spring_magic_step_chain.argtypes = [
        _c_vp, _c_i, _c_i, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp,
        _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_ip
    ]
    lib.pd_spring_magic_step_chain.restype = None
    lib.pd_spring_magic_step_coupled.argtypes = [
        _c_vp, _c_i, _c_ip, _c_ip, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp,
        _c_ip, _c_i, _c_d, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp
    ]
    lib.pd_spring_magic_step_coupled.restype = _c_i
    if hasattr(lib, "pd_spring_magic_step_coupled_v2"):
        lib.pd_spring_magic_step_coupled_v2.argtypes = [
            _c_vp, _c_i, _c_ip, _c_ip, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp,
            _c_ip, _c_i, _c_d, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp, _c_dp
        ]
        lib.pd_spring_magic_step_coupled_v2.restype = _c_i
    if hasattr(lib, "pd_batch_compute_mesh_normals"):
        lib.pd_batch_compute_mesh_normals.argtypes = [
            _c_i, _c_i, _c_i, _c_i, _c_i,
            _c_dp, _c_ip, _c_ip, _c_ip, _c_ip,
            _c_dp, _c_dp, _c_dp,
        ]
        lib.pd_batch_compute_mesh_normals.restype = _c_i
    if hasattr(lib, "pd_batch_compute_mesh_normals_v2"):
        lib.pd_batch_compute_mesh_normals_v2.argtypes = [
            _c_i, _c_i, _c_i, _c_i, _c_i,
            _c_dp, _c_ip, _c_ip, _c_ip, _c_ip,
            _c_ip, _c_ip, _c_i,
            _c_dp, _c_dp, _c_dp,
        ]
        lib.pd_batch_compute_mesh_normals_v2.restype = _c_i


def _prepare_shadow_dll_path(src_path):
    """Windows 下将原生 DLL 影子复制到 %TEMP%/PiaoDaiPlugin_native/ 后加载，彻底避免锁死插件目录导致无法升级/卸载/重编。"""
    if not sys.platform.startswith("win"):
        return src_path
    try:
        raw = src_path.read_bytes()
        h12 = hashlib.sha1(raw).hexdigest()[:12]
        shadow_dir = Path(tempfile.gettempdir()) / "PiaoDaiPlugin_native"
        shadow_dir.mkdir(parents=True, exist_ok=True)
        shadow_path = shadow_dir / "{}_{}{}".format(src_path.stem, h12, src_path.suffix)
        if not shadow_path.is_file() or shadow_path.stat().st_size != len(raw):
            tmp_path = shadow_dir / "{}_{}_{}.tmp".format(src_path.stem, h12, os.getpid())
            tmp_path.write_bytes(raw)
            try:
                os.replace(str(tmp_path), str(shadow_path))
            except OSError:
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
                if not shadow_path.is_file():
                    shutil.copy2(str(src_path), str(shadow_path))
        return shadow_path
    except Exception:
        return src_path


def unload_native_lib():
    """安全清理模块内库引用（DLL 已采用 %TEMP% 影子副本加载，严禁卸载原生句柄防 3ds Max 异常）。"""
    global _LIB, _LIB_PATH, _LIB_LOADED_ONCE
    _LIB = None
    _LIB_PATH = ""
    _LIB_LOADED_ONCE = False


def load_native_lib(extra_dirs=None, force_reload=False):
    global _LIB, _LIB_PATH, _LIB_LOADED_ONCE
    if _LIB_LOADED_ONCE and not force_reload:
        return _LIB
    _LIB_LOADED_ONCE = True
    _LIB = None
    _LIB_PATH = ""
    for p in _candidate_lib_paths(extra_dirs=extra_dirs):
        dir_h = None
        try:
            if sys.platform.startswith("win") and hasattr(os, "add_dll_directory"):
                try:
                    dir_h = os.add_dll_directory(str(p.parent))
                except Exception:
                    dir_h = None
            load_target = _prepare_shadow_dll_path(p)
            lib = ctypes.CDLL(str(load_target))
            _bind_signatures(lib)
            ver = int(lib.pd_core_version())
            if ver >= 262:
                if dir_h is not None:
                    _DLL_DIR_HANDLES.append(dir_h)
                _LIB = lib
                _LIB_PATH = str(p)
                return _LIB
            else:
                print(
                    "[飘带插件] 检测到旧版原生核 (ver={})，需要 v2.6.2 (ver>=262)；"
                    "已自动切换 Python 兼容核（请运行 编译C++极速核_build_dll.bat 重编 DLL）。".format(ver)
                )
        except Exception:
            pass
        if dir_h is not None:
            try:
                dir_h.close()
            except Exception:
                pass
    return None


def is_native_available():
    return load_native_lib() is not None


def set_native_max_threads(max_threads):
    lib = load_native_lib()
    if lib is not None and hasattr(lib, "pd_set_max_threads"):
        lib.pd_set_max_threads(int(max_threads))


def get_native_thread_count():
    lib = load_native_lib()
    if lib is not None and hasattr(lib, "pd_get_thread_count"):
        return int(lib.pd_get_thread_count())
    return 1


def batch_compute_mesh_normals_native(
    n_frames, orig_nv, faces, v_weld_id, n_welds, all_flat_verts, groups=None,
    smooth_adj_offsets=None, smooth_adj_indices=None, smooth_iters=0,
):
    """在 C++17 常驻线程池中跨帧并行计算变形网格（含可选降采样分组与拉普拉斯法线柔滑）的平滑焊接法线与包围盒。
    成功返回 (out_verts_flat_c, out_norms_flat_c, out_aabbs_flat_c, out_nv)，失败返回 None。
    """
    lib = load_native_lib()
    if lib is None or not hasattr(lib, "pd_batch_compute_mesh_normals"):
        return None
    n_f = int(n_frames)
    o_nv = int(orig_nv)
    nf = len(faces)
    if n_f <= 0 or o_nv <= 0 or nf <= 0 or int(n_welds) <= 0:
        return None
    if len(all_flat_verts) < n_f * o_nv * 3:
        return None

    has_groups = groups is not None and len(groups) > 0
    if has_groups:
        out_nv = len(groups)
        g_offs = [0]
        g_inds = []
        for g in groups:
            g_inds.extend(int(vi) for vi in g)
            g_offs.append(len(g_inds))
        g_offs_c = (_c_i * len(g_offs))(*g_offs)
        g_inds_c = (_c_i * max(1, len(g_inds)))(*g_inds) if g_inds else (_c_i * 1)(0)
    else:
        out_nv = o_nv
        g_offs_c = None
        g_inds_c = None

    if len(v_weld_id) != out_nv:
        return None

    raw_c = (_c_d * (n_f * o_nv * 3))(*all_flat_verts[: n_f * o_nv * 3])
    faces_c = (_c_i * (nf * 3))(*[int(i) for tri in faces for i in tri])
    weld_c = (_c_i * out_nv)(*[int(w) for w in v_weld_id])
    out_v_c = (_c_d * (n_f * out_nv * 3))() if has_groups else raw_c
    out_n_c = (_c_d * (n_f * out_nv * 3))()
    out_bb_c = (_c_d * (n_f * 6))()

    s_it = max(0, int(smooth_iters))
    if (
        s_it > 0
        and smooth_adj_offsets is not None
        and smooth_adj_indices is not None
        and len(smooth_adj_offsets) == int(n_welds) + 1
        and hasattr(lib, "pd_batch_compute_mesh_normals_v2")
    ):
        sa_offs_c = (_c_i * len(smooth_adj_offsets))(*[int(x) for x in smooth_adj_offsets])
        sa_inds_c = (_c_i * max(1, len(smooth_adj_indices)))(*[int(x) for x in smooth_adj_indices]) if smooth_adj_indices else (_c_i * 1)(0)
        ok = int(lib.pd_batch_compute_mesh_normals_v2(
            n_f, o_nv, out_nv, nf, int(n_welds),
            raw_c, g_offs_c, g_inds_c, faces_c, weld_c,
            sa_offs_c, sa_inds_c, s_it,
            out_v_c, out_n_c, out_bb_c,
        ))
    else:
        ok = int(lib.pd_batch_compute_mesh_normals(
            n_f, o_nv, out_nv, nf, int(n_welds),
            raw_c, g_offs_c, g_inds_c, faces_c, weld_c,
            out_v_c, out_n_c, out_bb_c,
        ))
    if not ok:
        return None
    return out_v_c, out_n_c, out_bb_c, out_nv


def get_engine_label():
    if is_native_available():
        nt = get_native_thread_count()
        return "C++17 极速核 ({}线程)".format(nt) if nt > 1 else "C++17 极速核"
    return "Python 兼容核"


def can_use_native_for_colliders(colliders):
    if not is_native_available():
        return False
    supported = {
        "sphere", "capsule", "tapered_capsule", "ellipsoid",
        "obb", "open_sleeve", "arc_shell", "plane", "mesh_tri",
    }
    for col in (colliders or ()):
        if col.get("type") not in supported:
            return False
    return True


def build_weft_pairs(root_positions_f0, lengths_list, max_gap_ratio=2.8):
    n_chains = len(root_positions_f0)
    if n_chains < 2:
        return []
    avg_len = 1.0
    all_lens = [float(x) for ls in lengths_list for x in ls if float(x) > 1e-4]
    if all_lens:
        avg_len = sum(all_lens) / float(len(all_lens))
    dists = {}
    nn_dists = []
    for i in range(n_chains):
        pi = root_positions_f0[i]
        best = 1e30
        for j in range(n_chains):
            if i == j:
                continue
            pj = root_positions_f0[j]
            d = math.sqrt((pi[0] - pj[0]) ** 2 + (pi[1] - pj[1]) ** 2 + (pi[2] - pj[2]) ** 2)
            dists[(i, j)] = d
            if d < best:
                best = d
        if best < 1e29:
            nn_dists.append(best)
    nn_dists.sort()
    med_nn = nn_dists[len(nn_dists) // 2] if nn_dists else avg_len
    max_gap = avg_len * float(max_gap_ratio)
    if n_chains >= 3 and med_nn > 1e-4:
        max_gap = min(max_gap, med_nn * 1.65)
    pairs_set = set()
    for i in range(n_chains):
        nbrs = sorted((dists[(i, j)], j) for j in range(n_chains) if j != i and dists[(i, j)] <= max_gap)
        for _d, j in nbrs[:2]:
            a, b = (i, j) if i < j else (j, i)
            pairs_set.add((a, b))
    return sorted(pairs_set)


class NativeCollisionScene:
    def __init__(self, lib=None):
        self._lib = lib if lib is not None else load_native_lib()
        self._ptr = self._lib.pd_scene_create() if self._lib is not None else None
        self._mesh_col_indices = []
        self._slot_map = []
        self._col_id_map = {}
        self._next_cid_int = 1
        self._uploaded_layout_sig = None

    @property
    def valid(self):
        return self._lib is not None and bool(self._ptr)

    def close(self):
        if self._lib is not None and self._ptr:
            try:
                self._lib.pd_scene_destroy(self._ptr)
            except Exception:
                pass
        self._ptr = None
        self._mesh_col_indices.clear()
        self._slot_map.clear()
        self._uploaded_layout_sig = None

    def __del__(self):
        self.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def clear_memory(self):
        if self.valid:
            self._lib.pd_scene_clear_memory(self._ptr)

    def _stable_cid_int(self, col_key):
        cid_int = self._col_id_map.get(col_key)
        if cid_int is None:
            cid_int = self._next_cid_int
            self._next_cid_int += 1
            self._col_id_map[col_key] = cid_int
        return cid_int

    @staticmethod
    def _sample_seq5(seq):
        if not seq:
            return None
        n = len(seq)
        return (n, seq[0], seq[n // 4], seq[n // 2], seq[(3 * n) // 4], seq[-1])

    @staticmethod
    def _col_key(col, idx):
        if col.get("cid") is not None:
            return col["cid"]
        if col.get("handle") is not None:
            return col["handle"]
        return idx

    def _layout_sig_for_colliders(self, colliders):
        sig = []
        for idx, col in enumerate(colliders or ()):
            ct = col.get("type")
            ck = self._col_key(col, idx)
            m_val_raw = col.get("margin_value")
            m_ovr = bool(col.get("margin_override", False)) and (m_val_raw is not None)
            ext = (
                bool(col.get("inverted", ct in ("open_sleeve", "arc_shell"))),
                m_ovr,
                float(m_val_raw) if m_val_raw is not None else 0.5,
                float(col.get("margin_offset", 0.0)),
                bool(col.get("repel_enabled", False)),
                float(col.get("repel_strength", 0.0)),
                bool(col.get("is_cloth_layer", False)),
            )
            if ct == "mesh_tri":
                vs = col.get("verts") or ()
                ns = col.get("normals") or ()
                vn = col.get("verts_next")
                nn = col.get("normals_next")
                faces = col.get("faces") or ()
                oflags = col.get("tri_open_flags")
                topo_tag = (
                    len(vs), len(faces), id(faces), id(oflags),
                    bool(col.get("is_submesh", False)),
                    bool(col.get("is_open_sheet", False)),
                )
                v_tag = (self._sample_seq5(vs), self._sample_seq5(ns))
                vn_tag = (self._sample_seq5(vn), self._sample_seq5(nn)) if vn is not None else None
                sig.append((ct, ck, topo_tag, v_tag, vn_tag, ext))
            elif ct == "sphere":
                sig.append((ct, ck, col["center"], float(col["radius"]), ext))
            elif ct == "capsule":
                sig.append((ct, ck, col["p0"], col["p1"], float(col["radius"]), ext))
            elif ct in ("tapered_capsule", "open_sleeve"):
                sig.append((ct, ck, col["p0"], col["p1"], float(col["r0"]), float(col["r1"]), ext))
            elif ct == "ellipsoid":
                sig.append((ct, ck, col["center"], col["axes"], col["radii"], ext))
            elif ct == "obb":
                sig.append((ct, ck, col["center"], col["axes"], col["half_extents"], ext))
            elif ct == "arc_shell":
                sig.append((ct, ck, col["p0"], col["p1"], float(col["r0"]), float(col["r1"]), col["u_axis"], col["v_axis"], float(col.get("half_angle_rad", 1.7453292519943295)), ext))
            elif ct == "plane":
                sig.append((ct, ck, col["point"], col.get("axes"), col.get("normal"), col.get("half_extents"), bool(col.get("bounded", True)), ext))
            else:
                sig.append((ct, ck, id(col), ext))
        return tuple(sig)

    def sync_colliders(self, colliders):
        if not self.valid:
            return False
        cols = colliders or ()
        if not cols:
            if self._uploaded_layout_sig is not None:
                self._lib.pd_scene_clear(self._ptr)
                self._mesh_col_indices.clear()
                self._slot_map.clear()
                self._uploaded_layout_sig = None
            return True

        new_sig = self._layout_sig_for_colliders(cols)
        if new_sig == self._uploaded_layout_sig:
            for slot_idx, col_idx in self._mesh_col_indices:
                self._lib.pd_scene_set_mesh_interp_t(self._ptr, slot_idx, float(cols[col_idx].get("interp_t", 0.0)))
            return True

        if (
            self._uploaded_layout_sig is not None
            and len(cols) == len(self._uploaded_layout_sig)
            and len(self._slot_map) == len(cols)
            and hasattr(self._lib, "pd_scene_update_mesh_pair_refit")
        ):
            has_analytic_upd = hasattr(self._lib, "pd_scene_update_analytic_geom")
            _ANALYTIC_TYPES = ("sphere", "capsule", "tapered_capsule", "open_sleeve", "ellipsoid", "obb", "arc_shell", "plane")
            can_refit = True
            changed_mesh_indices = []
            changed_analytic_indices = []
            for i, col in enumerate(cols):
                old_item = self._uploaded_layout_sig[i]
                new_item = new_sig[i]
                if old_item == new_item:
                    continue
                if (
                    self._slot_map[i] >= 0
                    and old_item[0] == "mesh_tri"
                    and new_item[0] == "mesh_tri"
                    and old_item[1] == new_item[1]
                    and old_item[2] == new_item[2]
                    and old_item[5] == new_item[5]
                ):
                    changed_mesh_indices.append(i)
                elif (
                    has_analytic_upd
                    and self._slot_map[i] >= 0
                    and old_item[0] == new_item[0]
                    and old_item[0] in _ANALYTIC_TYPES
                    and old_item[1] == new_item[1]
                    and old_item[-1] == new_item[-1]
                ):
                    changed_analytic_indices.append(i)
                else:
                    can_refit = False
                    break
            if can_refit and (changed_mesh_indices or changed_analytic_indices):
                all_ok = True
                for i in changed_analytic_indices:
                    col = cols[i]
                    ct = col.get("type")
                    vals = None
                    if ct == "sphere":
                        c = col["center"]
                        vals = (float(c[0]), float(c[1]), float(c[2]), float(col["radius"]))
                    elif ct == "capsule":
                        p0, p1 = col["p0"], col["p1"]
                        vals = (float(p0[0]), float(p0[1]), float(p0[2]), float(p1[0]), float(p1[1]), float(p1[2]), float(col["radius"]))
                    elif ct in ("tapered_capsule", "open_sleeve"):
                        p0, p1 = col["p0"], col["p1"]
                        vals = (float(p0[0]), float(p0[1]), float(p0[2]), float(p1[0]), float(p1[1]), float(p1[2]), float(col["r0"]), float(col["r1"]))
                    elif ct == "ellipsoid":
                        c = col["center"]
                        ux, uy, uz = col["axes"]
                        r3 = col["radii"]
                        vals = (
                            float(c[0]), float(c[1]), float(c[2]),
                            float(ux[0]), float(ux[1]), float(ux[2]),
                            float(uy[0]), float(uy[1]), float(uy[2]),
                            float(uz[0]), float(uz[1]), float(uz[2]),
                            float(r3[0]), float(r3[1]), float(r3[2]),
                        )
                    elif ct == "obb":
                        c = col["center"]
                        ux, uy, uz = col["axes"]
                        he = col["half_extents"]
                        vals = (
                            float(c[0]), float(c[1]), float(c[2]),
                            float(ux[0]), float(ux[1]), float(ux[2]),
                            float(uy[0]), float(uy[1]), float(uy[2]),
                            float(uz[0]), float(uz[1]), float(uz[2]),
                            float(he[0]), float(he[1]), float(he[2]),
                        )
                    elif ct == "arc_shell":
                        p0, p1 = col["p0"], col["p1"]
                        ua, va = col["u_axis"], col["v_axis"]
                        vals = (
                            float(p0[0]), float(p0[1]), float(p0[2]),
                            float(p1[0]), float(p1[1]), float(p1[2]),
                            float(col["r0"]), float(col["r1"]),
                            float(ua[0]), float(ua[1]), float(ua[2]),
                            float(va[0]), float(va[1]), float(va[2]),
                            float(col.get("half_angle_rad", 1.7453292519943295)),
                        )
                    elif ct == "plane":
                        pt = col["point"]
                        axes = col.get("axes")
                        bounded_f = 1.0 if col.get("bounded", True) else 0.0
                        if axes is None:
                            nv_raw = col.get("normal", (0.0, 0.0, 1.0))
                            nl = math.sqrt(nv_raw[0] ** 2 + nv_raw[1] ** 2 + nv_raw[2] ** 2)
                            n_v = (nv_raw[0] / nl, nv_raw[1] / nl, nv_raw[2] / nl) if nl > 1e-8 else (0.0, 0.0, 1.0)
                            ref = (1.0, 0.0, 0.0) if abs(n_v[0]) < 0.8 else (0.0, 1.0, 0.0)
                            ux_r = (ref[1] * n_v[2] - ref[2] * n_v[1], ref[2] * n_v[0] - ref[0] * n_v[2], ref[0] * n_v[1] - ref[1] * n_v[0])
                            ul = math.sqrt(ux_r[0] ** 2 + ux_r[1] ** 2 + ux_r[2] ** 2) or 1.0
                            ux = (ux_r[0] / ul, ux_r[1] / ul, ux_r[2] / ul)
                            uy = (n_v[1] * ux[2] - n_v[2] * ux[1], n_v[2] * ux[0] - n_v[0] * ux[2], n_v[0] * ux[1] - n_v[1] * ux[0])
                            axes = (ux, uy, n_v)
                            bounded_f = 0.0
                        ux, uy, uz = axes
                        he = col.get("half_extents", (50.0, 50.0))
                        vals = (
                            float(pt[0]), float(pt[1]), float(pt[2]),
                            float(ux[0]), float(ux[1]), float(ux[2]),
                            float(uy[0]), float(uy[1]), float(uy[2]),
                            float(uz[0]), float(uz[1]), float(uz[2]),
                            float(he[0]), float(he[1]), bounded_f,
                        )
                    if vals is None:
                        all_ok = False
                        break
                    p_arr = (_c_d * len(vals))(*vals)
                    if not int(self._lib.pd_scene_update_analytic_geom(self._ptr, int(self._slot_map[i]), p_arr, len(vals))):
                        all_ok = False
                        break
                if all_ok:
                    for i in changed_mesh_indices:
                        col = cols[i]
                        verts = col.get("verts") or ()
                        norms = col.get("normals") or ()
                        nv = len(verts)
                        if nv <= 0 or len(norms) != nv:
                            all_ok = False
                            break
                        v_arr = col.get("_flat_verts_c")
                        if v_arr is None or len(v_arr) != nv * 3:
                            v_arr = (_c_d * (nv * 3))(*[float(x) for p in verts for x in p])
                        n_arr = col.get("_flat_norms_c")
                        if n_arr is None or len(n_arr) != nv * 3:
                            n_arr = (_c_d * (nv * 3))(*[float(x) for p in norms for x in p])
                        vn = col.get("verts_next")
                        nn = col.get("normals_next")
                        vn_arr = col.get("_flat_verts_next_c") if (vn is not None and len(vn) == nv) else None
                        if vn is not None and len(vn) == nv and (vn_arr is None or len(vn_arr) != nv * 3):
                            vn_arr = (_c_d * (nv * 3))(*[float(x) for p in vn for x in p])
                        nn_arr = col.get("_flat_norms_next_c") if (nn is not None and len(nn) == nv) else None
                        if nn is not None and len(nn) == nv and (nn_arr is None or len(nn_arr) != nv * 3):
                            nn_arr = (_c_d * (nv * 3))(*[float(x) for p in nn for x in p])
                        it_v = float(col.get("interp_t", 0.0))
                        if not int(self._lib.pd_scene_update_mesh_pair_refit(
                            self._ptr, int(self._slot_map[i]), v_arr, nv, n_arr, vn_arr, nn_arr, it_v
                        )):
                            all_ok = False
                            break
                if all_ok:
                    self._mesh_col_indices = [
                        (int(self._slot_map[i]), i)
                        for i, c in enumerate(cols)
                        if self._slot_map[i] >= 0 and c.get("type") == "mesh_tri" and c.get("verts_next") is not None
                    ]
                    for slot_idx, col_idx in self._mesh_col_indices:
                        self._lib.pd_scene_set_mesh_interp_t(self._ptr, slot_idx, float(cols[col_idx].get("interp_t", 0.0)))
                    self._uploaded_layout_sig = new_sig
                    return True

        return self.upload_colliders(cols, layout_sig=new_sig)

    def upload_colliders(self, colliders, layout_sig=None):
        if not self.valid:
            return False
        self._lib.pd_scene_clear(self._ptr)
        self._mesh_col_indices.clear()
        self._slot_map.clear()

        for idx, col in enumerate(colliders or ()):
            ctype = col.get("type")
            col_key = self._col_key(col, idx)
            cid_int = self._stable_cid_int(col_key)
            m_off = float(col.get("margin_offset", 0.0))
            rep_en = 1 if col.get("repel_enabled") else 0
            rep_str = float(col.get("repel_strength", 0.0))
            m_val_raw = col.get("margin_value")
            m_ovr = 1 if (col.get("margin_override") and m_val_raw is not None) else 0
            m_val = float(m_val_raw) if m_val_raw is not None else 0.5
            default_inv = (ctype in ("open_sleeve", "arc_shell"))
            inv_f = 1 if bool(col.get("inverted", default_inv)) else 0
            slot_idx = -1

            if ctype == "sphere":
                c = col["center"]
                slot_idx = self._lib.pd_scene_add_sphere(
                    self._ptr, cid_int, float(c[0]), float(c[1]), float(c[2]),
                    float(col["radius"]), m_off, rep_en, rep_str
                )
            elif ctype == "capsule":
                p0, p1 = col["p0"], col["p1"]
                slot_idx = self._lib.pd_scene_add_capsule(
                    self._ptr, cid_int,
                    float(p0[0]), float(p0[1]), float(p0[2]),
                    float(p1[0]), float(p1[1]), float(p1[2]),
                    float(col["radius"]), m_off, rep_en, rep_str
                )
            elif ctype in ("tapered_capsule", "open_sleeve"):
                p0, p1 = col["p0"], col["p1"]
                is_sl = 1 if (ctype == "open_sleeve") else 0
                slot_idx = self._lib.pd_scene_add_tapered_capsule(
                    self._ptr, cid_int,
                    float(p0[0]), float(p0[1]), float(p0[2]),
                    float(p1[0]), float(p1[1]), float(p1[2]),
                    float(col["r0"]), float(col["r1"]), is_sl, m_off, rep_en, rep_str
                )
            elif ctype == "ellipsoid":
                c = col["center"]
                ux, uy, uz = col["axes"]
                r3 = col["radii"]
                axes9 = (_c_d * 9)(*(float(v) for ax in (ux, uy, uz) for v in ax))
                slot_idx = self._lib.pd_scene_add_ellipsoid(
                    self._ptr, cid_int, float(c[0]), float(c[1]), float(c[2]),
                    axes9, float(r3[0]), float(r3[1]), float(r3[2]), m_off, rep_en, rep_str
                )
            elif ctype == "obb":
                c = col["center"]
                ux, uy, uz = col["axes"]
                he = col["half_extents"]
                axes9 = (_c_d * 9)(*(float(v) for ax in (ux, uy, uz) for v in ax))
                slot_idx = self._lib.pd_scene_add_obb(
                    self._ptr, cid_int, float(c[0]), float(c[1]), float(c[2]),
                    axes9, float(he[0]), float(he[1]), float(he[2]), m_off, rep_en, rep_str
                )
            elif ctype == "arc_shell":
                p0, p1 = col["p0"], col["p1"]
                ua, va = col["u_axis"], col["v_axis"]
                uv_arr = (_c_d * 6)(ua[0], ua[1], ua[2], va[0], va[1], va[2])
                slot_idx = self._lib.pd_scene_add_arc_shell(
                    self._ptr, cid_int,
                    float(p0[0]), float(p0[1]), float(p0[2]),
                    float(p1[0]), float(p1[1]), float(p1[2]),
                    float(col["r0"]), float(col["r1"]),
                    uv_arr, float(col.get("half_angle_rad", 1.7453292519943295)),
                    1 if bool(col.get("inverted", True)) else 0,
                    m_off, rep_en, rep_str,
                )
            elif ctype == "plane":
                pt = col["point"]
                axes = col.get("axes")
                bounded_flag = 1 if col.get("bounded", True) else 0
                if axes is None:
                    nv_raw = col.get("normal", (0.0, 0.0, 1.0))
                    nl = math.sqrt(nv_raw[0] ** 2 + nv_raw[1] ** 2 + nv_raw[2] ** 2)
                    n_v = (nv_raw[0] / nl, nv_raw[1] / nl, nv_raw[2] / nl) if nl > 1e-8 else (0.0, 0.0, 1.0)
                    ref = (1.0, 0.0, 0.0) if abs(n_v[0]) < 0.8 else (0.0, 1.0, 0.0)
                    ux_r = (
                        ref[1] * n_v[2] - ref[2] * n_v[1],
                        ref[2] * n_v[0] - ref[0] * n_v[2],
                        ref[0] * n_v[1] - ref[1] * n_v[0],
                    )
                    ul = math.sqrt(ux_r[0] ** 2 + ux_r[1] ** 2 + ux_r[2] ** 2) or 1.0
                    ux = (ux_r[0] / ul, ux_r[1] / ul, ux_r[2] / ul)
                    uy = (
                        n_v[1] * ux[2] - n_v[2] * ux[1],
                        n_v[2] * ux[0] - n_v[0] * ux[2],
                        n_v[0] * ux[1] - n_v[1] * ux[0],
                    )
                    axes = (ux, uy, n_v)
                    bounded_flag = 0
                axes9 = (_c_d * 9)(*(float(v) for ax in axes for v in ax))
                he = col.get("half_extents", (50.0, 50.0))
                slot_idx = self._lib.pd_scene_add_plane(
                    self._ptr, cid_int, float(pt[0]), float(pt[1]), float(pt[2]),
                    axes9, float(he[0]), float(he[1]), bounded_flag,
                    m_off, rep_en, rep_str
                )
            elif ctype == "mesh_tri":
                verts = col.get("verts") or ()
                norms = col.get("normals") or ()
                faces = col.get("faces") or ()
                oflags = col.get("tri_open_flags")
                nv, nf = len(verts), len(faces)
                if nv <= 0 or nf <= 0 or len(norms) != nv:
                    self._slot_map.append(-1)
                    continue
                v_arr = col.get("_flat_verts_c")
                if v_arr is None or len(v_arr) != nv * 3:
                    v_arr = (_c_d * (nv * 3))(*[float(x) for p in verts for x in p])
                n_arr = col.get("_flat_norms_c")
                if n_arr is None or len(n_arr) != nv * 3:
                    n_arr = (_c_d * (nv * 3))(*[float(x) for p in norms for x in p])
                f_arr = (_c_i * (nf * 3))(*[int(i) for tri in faces for i in tri])
                o_arr = (_c_u8 * nf)(*[int(x) for x in oflags]) if (oflags is not None and len(oflags) == nf) else None
                vn = col.get("verts_next")
                nn = col.get("normals_next")
                vn_arr = col.get("_flat_verts_next_c") if (vn is not None and len(vn) == nv) else None
                if vn is not None and len(vn) == nv and (vn_arr is None or len(vn_arr) != nv * 3):
                    vn_arr = (_c_d * (nv * 3))(*[float(x) for p in vn for x in p])
                nn_arr = col.get("_flat_norms_next_c") if (nn is not None and len(nn) == nv) else None
                if nn is not None and len(nn) == nv and (nn_arr is None or len(nn_arr) != nv * 3):
                    nn_arr = (_c_d * (nv * 3))(*[float(x) for p in nn for x in p])
                slot_idx = self._lib.pd_scene_add_tri_mesh(
                    self._ptr, cid_int, v_arr, nv, n_arr, f_arr, nf, o_arr,
                    vn_arr, nn_arr, float(col.get("interp_t", 0.0)),
                    float(col.get("max_radius", 6.0)),
                    1 if col.get("is_submesh") else 0,
                    1 if col.get("is_open_sheet") else 0,
                    m_off, rep_en, rep_str
                )
                if slot_idx >= 0 and vn_arr is not None:
                    self._mesh_col_indices.append((slot_idx, idx))

            self._slot_map.append(int(slot_idx))
            if slot_idx >= 0:
                self._lib.pd_scene_set_collider_ext(self._ptr, int(slot_idx), m_ovr, m_val, inv_f)
                if hasattr(self._lib, "pd_scene_set_collider_cloth_layer"):
                    self._lib.pd_scene_set_collider_cloth_layer(
                        self._ptr, int(slot_idx), 1 if col.get("is_cloth_layer") else 0
                    )

        self._uploaded_layout_sig = layout_sig if layout_sig is not None else (self._layout_sig_for_colliders(colliders) if colliders else None)
        return True

    @staticmethod
    def encode_sample_id(sample_id):
        if sample_id is None:
            return -1
        if isinstance(sample_id, int):
            return int(sample_id) & 0x1FFFFFFF
        if not isinstance(sample_id, tuple) or not sample_id:
            return -1
        tag = sample_id[0]
        if len(sample_id) == 4 and tag == "weft":
            _t, pi, j, si = sample_id
            return 0x20000000 | ((int(pi) & 0x1FFFF) << 12) | ((int(j) & 0x3FF) << 2) | (int(si) & 0x3)
        if len(sample_id) == 2 and tag == "vbridge":
            return 0x40000000 | (int(sample_id[1]) & 0xFFF)
        if len(sample_id) == 2 and tag == "skin":
            return 0x50000000 | (int(sample_id[1]) & 0xFFF)
        if len(sample_id) == 3 and tag == "skin":
            return 0x50000000 | ((int(sample_id[1]) & 0xF) << 12) | (int(sample_id[2]) & 0xFFF)
        if len(sample_id) == 2 and isinstance(tag, tuple) and len(tag) == 2:
            sub_bit = 0 if sample_id[1] == "mid" else 1
            return ((int(tag[0]) & 0xFFF) << 12) | ((int(tag[1]) & 0x7FF) << 1) | sub_bit
        return -1

    def upload_rest_clearances(self, rest_clearances):
        if not self.valid or not rest_clearances:
            return
        for (col_key, sample_id), d0 in rest_clearances.items():
            cid_int = self._stable_cid_int(col_key)
            sid = self.encode_sample_id(sample_id)
            if sid >= 0:
                self._lib.pd_scene_set_rest_clearance(self._ptr, int(cid_int), int(sid), float(d0))

    def resolve_points_batch(
        self,
        points,
        ref_scales,
        sample_ids,
        floor_enabled=False,
        floor_z=0.0,
        margin=0.5,
        softness=0.55,
        fit_rest_pose=False,
        com_xy=None,
        allow_relax_rest=True,
    ):
        """使用已上传的 C++17 BVH 碰撞场景一次性批量求解全部布面/桥接采样点，提速 30~80 倍。"""
        n = len(points)
        if not self.valid or n <= 0:
            return None
        in_pts = (_c_d * (n * 3))(*[float(c) for p in points for c in p])
        out_pts = (_c_d * (n * 3))()
        out_pens = (_c_d * n)()
        sids = (_c_i * n)(*[self.encode_sample_id(sid) for sid in sample_ids])
        has_com = 1 if com_xy is not None else 0
        cx = float(com_xy[0]) if com_xy is not None else 0.0
        cy = float(com_xy[1]) if com_xy is not None else 0.0
        if hasattr(self._lib, "pd_resolve_points_batch_v2"):
            rs_arr = (_c_d * n)(*[float(r) for r in ref_scales])
            self._lib.pd_resolve_points_batch_v2(
                self._ptr, n, in_pts, rs_arr,
                1 if floor_enabled else 0, float(floor_z), float(margin), float(softness),
                sids, 1 if fit_rest_pose else 0, has_com, cx, cy, 1 if allow_relax_rest else 0,
                out_pts, out_pens,
            )
        else:
            avg_rs = (sum(float(r) for r in ref_scales) / float(n)) if ref_scales else 1.0
            self._lib.pd_resolve_points_batch(
                self._ptr, n, in_pts,
                1 if floor_enabled else 0, float(floor_z), float(margin), float(softness), float(avg_rs),
                sids, 1 if fit_rest_pose else 0, has_com, cx, cy, 1 if allow_relax_rest else 0,
                out_pts, out_pens,
            )
        res_pts = [(out_pts[i * 3], out_pts[i * 3 + 1], out_pts[i * 3 + 2]) for i in range(n)]
        res_pens = [out_pens[i] for i in range(n)]
        return res_pts, res_pens

    def resolve_segment_ex(
        self,
        joint_pos,
        tip_pos,
        length,
        vel=(0.0, 0.0, 0.0),
        floor_enabled=False,
        floor_z=0.0,
        margin=0.5,
        friction=0.25,
        side_hint=None,
        softness=0.55,
        seg_id=(0, 0),
        floor_layer_offset=0.0,
        floor_spread=True,
        outward_dir=None,
        fit_rest_pose=False,
        com_xy=None,
        allow_relax_rest=False,
    ):
        """使用已上传的 C++17 BVH 场景对单根骨节做连续防穿安全投影（供锚点补差后的防穿保护复用）。"""
        if not self.valid:
            return None
        j3 = (_c_d * 3)(float(joint_pos[0]), float(joint_pos[1]), float(joint_pos[2]))
        t3 = (_c_d * 3)(float(tip_pos[0]), float(tip_pos[1]), float(tip_pos[2]))
        v3 = (_c_d * 3)(float(vel[0]), float(vel[1]), float(vel[2]))
        sh3 = (_c_d * 3)(float(side_hint[0]), float(side_hint[1]), float(side_hint[2])) if side_hint is not None else None
        od3 = (_c_d * 3)(float(outward_dir[0]), float(outward_dir[1]), float(outward_dir[2])) if outward_dir is not None else None
        if isinstance(seg_id, tuple) and len(seg_id) == 2 and isinstance(seg_id[0], int) and isinstance(seg_id[1], int):
            sid_int = ((int(seg_id[0]) & 0xFFF) << 11) | (int(seg_id[1]) & 0x7FF)
        else:
            sid_int = -1
        has_com = 1 if com_xy is not None else 0
        cx = float(com_xy[0]) if com_xy is not None else 0.0
        cy = float(com_xy[1]) if com_xy is not None else 0.0
        out_t3 = (_c_d * 3)()
        out_v3 = (_c_d * 3)()
        out_col = _c_i(0)
        out_p3 = (_c_d * 3)()
        self._lib.pd_resolve_segment_ex(
            self._ptr, j3, t3, float(length), v3,
            1 if floor_enabled else 0, float(floor_z), float(margin), float(friction),
            sh3, float(softness), int(sid_int), float(floor_layer_offset),
            1 if floor_spread else 0, od3, 1 if fit_rest_pose else 0,
            has_com, cx, cy, 1 if allow_relax_rest else 0,
            out_t3, out_v3, ctypes.byref(out_col), out_p3,
        )
        return (
            (out_t3[0], out_t3[1], out_t3[2]),
            (out_v3[0], out_v3[1], out_v3[2]),
            bool(out_col.value != 0),
            (out_p3[0], out_p3[1], out_p3[2]),
        )

    def upload_self_rest_dists(self, rest_pair_dists):
        if not self.valid or not rest_pair_dists:
            return
        for (ca, ja, cb, jb), d0 in rest_pair_dists.items():
            self._lib.pd_scene_set_self_rest_dist(self._ptr, int(ca), int(ja), int(cb), int(jb), float(d0))

    def set_interp_t(self, t):
        if not self.valid:
            return
        ft = float(t)
        for slot_idx, _col_idx in self._mesh_col_indices:
            self._lib.pd_scene_set_mesh_interp_t(self._ptr, slot_idx, ft)

    def step_coupled(
        self, lengths_list, roots, bf_list, rels_list, carry_list, states,
        params_dict, outward_dirs=None, rel_wind_vecs=None, weft_pairs=None, weft_strength=0.0,
        return_pushes=False,
    ):
        if not self.valid or not lengths_list:
            return None
        try:
            return self._step_coupled_inner(
                lengths_list, roots, bf_list, rels_list, carry_list, states,
                params_dict, outward_dirs=outward_dirs, rel_wind_vecs=rel_wind_vecs,
                weft_pairs=weft_pairs, weft_strength=weft_strength, return_pushes=return_pushes,
            )
        except Exception as exc:
            print("[飘带插件] C++ 核步进异常，自动降级 Python 兼容核:", exc)
            return None

    def _step_coupled_inner(
        self, lengths_list, roots, bf_list, rels_list, carry_list, states,
        params_dict, outward_dirs=None, rel_wind_vecs=None, weft_pairs=None, weft_strength=0.0,
        return_pushes=False,
    ):
        n_chains = len(lengths_list)
        offsets, clens, tot = [], [], 0
        for ls in lengths_list:
            offsets.append(tot)
            nc = len(ls)
            clens.append(nc)
            tot += nc
        if tot <= 0:
            return None

        offs_a = (_c_i * n_chains)(*offsets)
        clens_a = (_c_i * n_chains)(*clens)
        lens_a = (_c_d * tot)(*[float(x) for ls in lengths_list for x in ls])
        roots_a = (_c_d * (n_chains * 3))(*[float(c) for p in roots for c in p])
        bf_a = (_c_d * (tot * 9))(*[float(v) for bf in bf_list for m in bf for r in m for v in r])
        rl_a = (_c_d * (tot * 9))(*[float(v) for rl in rels_list for m in rl for r in m for v in r])
        cry_a = (_c_d * (n_chains * 3))(*[float(c) for p in carry_list for c in p])

        outw_a = None
        if outward_dirs is not None and len(outward_dirs) == n_chains:
            flat_o = []
            has_any_o = False
            for p in outward_dirs:
                if p is None:
                    flat_o.extend((0.0, 0.0, 0.0))
                else:
                    flat_o.extend((float(p[0]), float(p[1]), float(p[2])))
                    has_any_o = True
            if has_any_o:
                outw_a = (_c_d * (n_chains * 3))(*flat_o)

        rw_a = None
        if rel_wind_vecs is not None and len(rel_wind_vecs) == n_chains:
            flat_rw = []
            has_any_rw = False
            for wv in rel_wind_vecs:
                if wv is None:
                    flat_rw.extend((0.0, 0.0, 0.0))
                else:
                    wx, wy, wz = float(wv[0]), float(wv[1]), float(wv[2])
                    flat_rw.extend((wx, wy, wz))
                    if (wx * wx + wy * wy + wz * wz) > 1e-10:
                        has_any_rw = True
            if has_any_rw:
                rw_a = (_c_d * (n_chains * 3))(*flat_rw)

        tips_l, dirs_l, sides_l, vels_l = [], [], [], []
        for c_i in range(n_chains):
            st = states[c_i]
            nc = clens[c_i]
            vels = st.get("vels")
            if not vels or len(vels) != nc:
                vels = [(0.0, 0.0, 0.0)] * nc
            for j in range(nc):
                tips_l.extend(st["tips"][j])
                dirs_l.extend(st["dirs"][j])
                sides_l.extend(st["sides"][j])
                vels_l.extend(vels[j])

        t_a = (_c_d * (tot * 3))(*tips_l)
        d_a = (_c_d * (tot * 3))(*dirs_l)
        s_a = (_c_d * (tot * 3))(*sides_l)
        v_a = (_c_d * (tot * 3))(*vels_l)
        of_a = (_c_d * (tot * 9))()
        op_a = (_c_d * (tot * 3))() if return_pushes else None
        max_disp = _c_d(0.0)

        p = params_dict
        fm_anchor = bool(p.get("follow_mode_anchor")) or (p.get("follow_mode") in ("guide_keys", "pin_ends"))
        prm_a = (_c_d * 36)(
            float(p.get("sp_base", 0.35)), float(p.get("xsp_base", 0.35)), float(p.get("sc_motion", 1.0)),
            float(p.get("gravity", 0.0)), 1.0 if p.get("affect_root") else 0.0, float(max(1, int(p.get("subs", 1)))),
            float(p.get("pin_env", 1.0)), float(p.get("approach_r", 0.0)), 1.0 if fm_anchor else 0.0,
            float(p.get("wind_strength", 0.0)), float(p.get("wind_dir_deg", 0.0)), float(p.get("wind_gust", 0.35)),
            float(p.get("time_frame", 0.0)), 1.0 if p.get("loop_mode") else 0.0, float(p.get("loop_span", 0.0)),
            1.0 if p.get("col_enabled") else 0.0, 1.0 if p.get("col_floor_en") else 0.0, float(p.get("col_floor_z", 0.0)),
            float(p.get("col_floor_layer_offset", 0.0)), 1.0 if p.get("col_floor_spread", True) else 0.0, float(p.get("col_floor_drag", 0.55)),
            float(p.get("col_margin", 0.5)), float(p.get("col_friction", 0.25)), float(p.get("col_softness", 0.55)),
            float(int(p.get("col_start_joint", 1))), 1.0 if p.get("col_fit_rest") else 0.0, 1.0 if p.get("com_xy") is not None else 0.0,
            float(p["com_xy"][0]) if p.get("com_xy") is not None else 0.0, float(p["com_xy"][1]) if p.get("com_xy") is not None else 0.0,
            1.0 if p.get("allow_relax_rest", True) else 0.0,
            float(p.get("inertia_scale", 1.0)), float(p.get("max_root_step", 0.0)),
            float(p.get("max_bend_deg", 0.0)), float(p.get("self_col_radius", 0.0)),
            float(int(p.get("stiffness_profile_id", 0))), float(p.get("guide_pull", 0.0)),
        )

        wp_a, n_wp = None, 0
        if weft_pairs and float(weft_strength) > 1e-4:
            n_wp = len(weft_pairs)
            wp_a = (_c_i * (n_wp * 2))(*[int(x) for pair in weft_pairs for x in pair])

        if hasattr(self._lib, "pd_spring_magic_step_coupled_v2"):
            rc_hit = int(self._lib.pd_spring_magic_step_coupled_v2(
                self._ptr, n_chains, offs_a, clens_a, lens_a, roots_a, bf_a, rl_a,
                cry_a, outw_a, rw_a, prm_a, wp_a, n_wp, float(weft_strength),
                t_a, d_a, s_a, v_a, of_a, op_a, ctypes.byref(max_disp)
            ))
        else:
            rc_hit = int(self._lib.pd_spring_magic_step_coupled(
                self._ptr, n_chains, offs_a, clens_a, lens_a, roots_a, bf_a, rl_a,
                cry_a, outw_a, prm_a, wp_a, n_wp, float(weft_strength),
                t_a, d_a, s_a, v_a, of_a, op_a, ctypes.byref(max_disp)
            ))
        if rc_hit < 0:
            return None
        any_hit = (rc_hit > 0)

        out_frames, new_states, out_pushes = [], [], []
        for c_i in range(n_chains):
            off, nc = offsets[c_i], clens[c_i]
            cf, nt, nd, ns, nv, cp = [], [], [], [], [], []
            for j in range(nc):
                gi = off + j
                f9 = gi * 9
                v3 = gi * 3
                cf.append(((of_a[f9], of_a[f9 + 1], of_a[f9 + 2]), (of_a[f9 + 3], of_a[f9 + 4], of_a[f9 + 5]), (of_a[f9 + 6], of_a[f9 + 7], of_a[f9 + 8])))
                nt.append((t_a[v3], t_a[v3 + 1], t_a[v3 + 2]))
                nd.append((d_a[v3], d_a[v3 + 1], d_a[v3 + 2]))
                ns.append((s_a[v3], s_a[v3 + 1], s_a[v3 + 2]))
                nv.append((v_a[v3], v_a[v3 + 1], v_a[v3 + 2]))
                if op_a is not None:
                    cp.append((op_a[v3], op_a[v3 + 1], op_a[v3 + 2]))
            out_frames.append(cf)
            new_states.append({"root": roots[c_i], "tips": nt, "dirs": nd, "sides": ns, "vels": nv})
            if op_a is not None:
                out_pushes.append(cp)
        if return_pushes:
            return out_frames, new_states, float(max_disp.value), any_hit, out_pushes
        return out_frames, new_states, float(max_disp.value), any_hit
