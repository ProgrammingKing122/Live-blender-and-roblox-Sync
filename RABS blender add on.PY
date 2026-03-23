bl_info = {
    "name": "Roblox Live Sync Final",
    "author": "OpenAI",
    "version": (3, 1, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Roblox Sync",
    "category": "Object"
}

import bpy
import bmesh
import json
import time
import uuid
import threading
from mathutils import Matrix, Vector
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8765
TIMER_INTERVAL = 0.15
MESH_INTERVAL = 0.12
NSKEY = "__robloxlivesyncruntime__"

M = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)))
MINV = M.inverted()

ROBLOX_MATERIALS = [
    ("Plastic", "Plastic", ""),
    ("SmoothPlastic", "SmoothPlastic", ""),
    ("Neon", "Neon", ""),
    ("Wood", "Wood", ""),
    ("WoodPlanks", "WoodPlanks", ""),
    ("Marble", "Marble", ""),
    ("Slate", "Slate", ""),
    ("Concrete", "Concrete", ""),
    ("Granite", "Granite", ""),
    ("Brick", "Brick", ""),
    ("Pebble", "Pebble", ""),
    ("Cobblestone", "Cobblestone", ""),
    ("Rock", "Rock", ""),
    ("Sand", "Sand", ""),
    ("Fabric", "Fabric", ""),
    ("Foil", "Foil", ""),
    ("Glass", "Glass", ""),
    ("Metal", "Metal", ""),
    ("CorrodedMetal", "CorrodedMetal", ""),
    ("DiamondPlate", "DiamondPlate", ""),
    ("ForceField", "ForceField", ""),
    ("Grass", "Grass", ""),
    ("Ice", "Ice", ""),
    ("Mud", "Mud", ""),
    ("Ground", "Ground", ""),
    ("Asphalt", "Asphalt", ""),
    ("Salt", "Salt", ""),
    ("Snow", "Snow", ""),
    ("CrackedLava", "CrackedLava", ""),
    ("Basalt", "Basalt", ""),
    ("Limestone", "Limestone", ""),
    ("Pavement", "Pavement", "")
]

runtime = {
    "running": False,
    "server": None,
    "server_thread": None,
    "state": {
        "ok": True,
        "revision": 0,
        "objects": {},
        "removed": [],
        "stats": {
            "object_count": 0,
            "mesh_count": 0,
            "tri_count": 0,
            "last_feedback_count": 0,
            "last_feedback_time": 0.0
        }
    },
    "feedback_queue": [],
    "last_mesh_hash": {},
    "last_mesh_time": {},
    "last_transform_hash": {},
    "last_seen_ids": set(),
    "timer_registered": False
}


def new_id():
    return str(uuid.uuid4())


def vec_list(v):
    return [round(float(v.x), 6), round(float(v.y), 6), round(float(v.z), 6)]


def convert_vector(v):
    return M @ v


def inverse_convert_vector(v):
    return MINV @ v


def clean_name(name):
    if not isinstance(name, str) or not name:
        return "Object"
    name = name.replace("_", " ")
    out = []
    for ch in name:
        if ch.isalnum() or ch == " ":
            out.append(ch)
    text = "".join(out)
    text = " ".join(text.split())
    return text if text else "Object"


def scene_syncable_objects():
    result = []
    scene = bpy.context.scene
    for obj in scene.objects:
        if obj.hide_get():
            continue
        if obj.hide_viewport:
            continue
        if not obj.visible_get():
            continue
        if obj.type == "MESH":
            result.append(obj)
    return result


def ensure_sync_id(obj, used_ids):
    obj_id = obj.get("__robloxsyncid")
    if not isinstance(obj_id, str) or not obj_id or obj_id in used_ids:
        obj_id = new_id()
        obj["__robloxsyncid"] = obj_id
    used_ids.add(obj_id)
    return obj_id


def get_material_data(obj):
    color = [0.8, 0.8, 0.8]
    roughness = 0.5
    metallic = 0.0

    mat = obj.active_material
    if mat:
        if getattr(mat, "use_nodes", False) and mat.node_tree:
            for node in mat.node_tree.nodes:
                if node.type == "BSDF_PRINCIPLED":
                    try:
                        c = node.inputs["Base Color"].default_value
                        color = [float(c[0]), float(c[1]), float(c[2])]
                    except Exception:
                        pass
                    try:
                        roughness = float(node.inputs["Roughness"].default_value)
                    except Exception:
                        pass
                    try:
                        metallic = float(node.inputs["Metallic"].default_value)
                    except Exception:
                        pass
                    break
        else:
            try:
                c = mat.diffuse_color
                color = [float(c[0]), float(c[1]), float(c[2])]
            except Exception:
                pass
            try:
                roughness = float(mat.roughness)
            except Exception:
                pass
            try:
                metallic = float(mat.metallic)
            except Exception:
                pass

    return {
        "color": color,
        "roughness": roughness,
        "metallic": metallic
    }


def ensure_material_slot(obj):
    if obj.type != "MESH":
        return None
    if obj.active_material:
        return obj.active_material

    mat = bpy.data.materials.new(name=clean_name(obj.name) + " Material")
    mat.use_nodes = True
    if len(obj.data.materials) == 0:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0] = mat
    obj.active_material = mat
    return mat


def apply_color_to_material(obj, color, roughness, metallic):
    mat = ensure_material_slot(obj)
    if not mat:
        return

    if mat.use_nodes and mat.node_tree:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                try:
                    node.inputs["Base Color"].default_value = (color[0], color[1], color[2], 1.0)
                except Exception:
                    pass
                try:
                    node.inputs["Roughness"].default_value = roughness
                except Exception:
                    pass
                try:
                    node.inputs["Metallic"].default_value = metallic
                except Exception:
                    pass
                break
    else:
        try:
            mat.diffuse_color = (color[0], color[1], color[2], 1.0)
        except Exception:
            pass
        try:
            mat.roughness = roughness
        except Exception:
            pass
        try:
            mat.metallic = metallic
        except Exception:
            pass


def get_eval_mesh(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    obj_eval = obj.evaluated_get(depsgraph)
    mesh = obj_eval.to_mesh()
    return obj_eval, mesh


def clear_eval_mesh(obj_eval):
    try:
        obj_eval.to_mesh_clear()
    except Exception:
        pass


def mesh_is_block(mesh):
    try:
        if not mesh:
            return False
        if len(mesh.polygons) != 6:
            return False
        if len(mesh.vertices) != 8:
            return False

        for poly in mesh.polygons:
            if len(poly.vertices) != 4:
                return False

        local_positions = []
        for v in mesh.vertices:
            local_positions.append((
                round(float(v.co.x), 5),
                round(float(v.co.y), 5),
                round(float(v.co.z), 5)
            ))

        xs = sorted(set(v[0] for v in local_positions))
        ys = sorted(set(v[1] for v in local_positions))
        zs = sorted(set(v[2] for v in local_positions))

        if len(xs) != 2 or len(ys) != 2 or len(zs) != 2:
            return False

        expected = set()
        for x in xs:
            for y in ys:
                for z in zs:
                    expected.add((x, y, z))

        return set(local_positions) == expected
    except Exception:
        return False


def get_primitive_payload(obj):
    obj_eval, mesh = get_eval_mesh(obj)
    if not mesh:
        clear_eval_mesh(obj_eval)
        return {"primitive_type": "MESH", "primitive_size": None}

    is_block = mesh_is_block(mesh)
    clear_eval_mesh(obj_eval)

    if is_block:
        dims = obj.dimensions
        size = convert_vector(Vector((abs(dims.x), abs(dims.y), abs(dims.z))))
        size = Vector((abs(size.x), abs(size.y), abs(size.z)))
        return {
            "primitive_type": "BLOCK",
            "primitive_size": vec_list(size)
        }

    return {
        "primitive_type": "MESH",
        "primitive_size": None
    }


def build_mesh(obj):
    if obj.mode == "EDIT" and bpy.context.active_object == obj:
        return None

    primitive = get_primitive_payload(obj)
    if primitive["primitive_type"] == "BLOCK":
        return {
            "primitive_type": "BLOCK",
            "primitive_size": primitive["primitive_size"],
            "verts": [],
            "tris": [],
            "tri_normals": [],
            "tri_count": 12,
            "mesh_hash": json.dumps(
                {"primitive_type": "BLOCK", "primitive_size": primitive["primitive_size"]},
                sort_keys=True,
                separators=(",", ":")
            )
        }

    depsgraph = bpy.context.evaluated_depsgraph_get()
    obj_eval = obj.evaluated_get(depsgraph)
    mesh = obj_eval.to_mesh()
    if not mesh:
        return None

    try:
        mesh.calc_normals_split()
    except Exception:
        pass

    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()

    try:
        mesh.calc_loop_triangles()
        mesh.calc_normals_split()
    except Exception:
        pass

    _loc, _rot, scale = obj.matrix_world.decompose()

    verts = []
    tris = []
    tri_normals = []
    vertex_map = {}

    def make_key(pos, normal):
        return (
            round(float(pos.x), 6), round(float(pos.y), 6), round(float(pos.z), 6),
            round(float(normal.x), 6), round(float(normal.y), 6), round(float(normal.z), 6)
        )

    if hasattr(mesh, "loop_triangles"):
        for tri in mesh.loop_triangles:
            tri_indices = []
            tri_normal_set = []

            for i, loop_index in enumerate(tri.loops):
                v = mesh.vertices[tri.vertices[i]]
                scaled = Vector((v.co.x * scale.x, v.co.y * scale.y, v.co.z * scale.z))
                converted_pos = convert_vector(scaled)

                n = mesh.loops[loop_index].normal.copy()
                converted_normal = convert_vector(n)
                if converted_normal.length > 0:
                    converted_normal.normalize()

                key = make_key(converted_pos, converted_normal)
                if key in vertex_map:
                    vert_index = vertex_map[key]
                else:
                    vert_index = len(verts)
                    vertex_map[key] = vert_index
                    verts.append(vec_list(converted_pos))

                tri_indices.append(vert_index)
                tri_normal_set.append(vec_list(converted_normal))

            tris.append(tri_indices)
            tri_normals.append(tri_normal_set)

    obj_eval.to_mesh_clear()

    mesh_hash = json.dumps(
        {
            "primitive_type": "MESH",
            "verts": verts,
            "tris": tris,
            "tri_normals": tri_normals
        },
        sort_keys=True,
        separators=(",", ":")
    )

    return {
        "primitive_type": "MESH",
        "primitive_size": None,
        "verts": verts,
        "tris": tris,
        "tri_normals": tri_normals,
        "tri_count": len(tris),
        "mesh_hash": mesh_hash
    }


def get_group_payload(obj):
    if getattr(obj, "rbxsyncgrouped", False):
        group_id = getattr(obj, "rbxsyncgroupid", "")
        group_name = getattr(obj, "rbxsyncgroupname", "")
        if not group_id:
            group_id = new_id()
            obj.rbxsyncgroupid = group_id
        if not group_name:
            group_name = "Group " + clean_name(obj.name)
            obj.rbxsyncgroupname = group_name
        return {
            "grouped": True,
            "group_id": group_id,
            "group_name": group_name
        }

    return {
        "grouped": False,
        "group_id": "",
        "group_name": ""
    }


def get_object_payload(obj):
    loc, rot, _scale = obj.matrix_world.decompose()
    rot_bl = rot.to_matrix()
    rot_rb = M @ rot_bl @ MINV
    pos = convert_vector(loc)
    material_data = get_material_data(obj)
    primitive = get_primitive_payload(obj)
    group = get_group_payload(obj)

    return {
        "object_type": "MESH",
        "name": clean_name(obj.name),
        "position": vec_list(pos),
        "basis_x": vec_list(rot_rb.col[0]),
        "basis_y": vec_list(rot_rb.col[1]),
        "basis_z": vec_list(rot_rb.col[2]),
        "visible": True,
        "color": material_data["color"],
        "roughness": round(float(material_data["roughness"]), 6),
        "metallic": round(float(material_data["metallic"]), 6),
        "roblox_material": getattr(obj, "rbxsyncmaterial", "SmoothPlastic"),
        "anchored": bool(getattr(obj, "rbxsyncanchored", True)),
        "can_collide": bool(getattr(obj, "rbxsynccancollide", False)),
        "can_touch": bool(getattr(obj, "rbxsynccantouch", False)),
        "can_query": bool(getattr(obj, "rbxsynccanquery", True)),
        "cast_shadow": bool(getattr(obj, "rbxsynccastshadow", True)),
        "locked": bool(getattr(obj, "rbxsynclocked", False)),
        "massless": bool(getattr(obj, "rbxsyncmassless", False)),
        "double_sided": bool(getattr(obj, "rbxsyncdoublesided", False)),
        "transparency": round(float(getattr(obj, "rbxsynctransparency", 0.0)), 6),
        "grouped": group["grouped"],
        "group_id": group["group_id"],
        "group_name": clean_name(group["group_name"]),
        "primitive_type": primitive["primitive_type"],
        "primitive_size": primitive["primitive_size"]
    }


def find_object_by_sync_id(sync_id):
    for obj in bpy.data.objects:
        if obj.get("__robloxsyncid") == sync_id:
            return obj
    return None


def apply_feedback_entry(entry):
    sync_id = entry.get("id")
    if not sync_id:
        return False

    obj = find_object_by_sync_id(sync_id)
    if not obj or obj.type != "MESH":
        return False

    obj["__rbxsyncfeedbackuntil"] = time.time() + 0.8

    name = entry.get("name")
    if isinstance(name, str) and name.strip():
        obj.name = clean_name(name)

    try:
        p = entry.get("position", [0, 0, 0])
        bx = entry.get("basis_x", [1, 0, 0])
        by = entry.get("basis_y", [0, 1, 0])
        bz = entry.get("basis_z", [0, 0, 1])

        pos_rb = Vector((float(p[0]), float(p[1]), float(p[2])))
        bx_rb = Vector((float(bx[0]), float(bx[1]), float(bx[2])))
        by_rb = Vector((float(by[0]), float(by[1]), float(by[2])))
        bz_rb = Vector((float(bz[0]), float(bz[1]), float(bz[2])))

        pos_bl = inverse_convert_vector(pos_rb)
        rot_rb = Matrix((bx_rb, by_rb, bz_rb)).transposed()
        rot_bl = MINV @ rot_rb @ M
        obj.matrix_world = Matrix.Translation(pos_bl) @ rot_bl.to_4x4()
    except Exception:
        pass

    if "roblox_material" in entry:
        obj.rbxsyncmaterial = str(entry.get("roblox_material") or "SmoothPlastic")
    if "anchored" in entry:
        obj.rbxsyncanchored = bool(entry.get("anchored"))
    if "can_collide" in entry:
        obj.rbxsynccancollide = bool(entry.get("can_collide"))
    if "can_touch" in entry:
        obj.rbxsynccantouch = bool(entry.get("can_touch"))
    if "can_query" in entry:
        obj.rbxsynccanquery = bool(entry.get("can_query"))
    if "cast_shadow" in entry:
        obj.rbxsynccastshadow = bool(entry.get("cast_shadow"))
    if "locked" in entry:
        obj.rbxsynclocked = bool(entry.get("locked"))
    if "massless" in entry:
        obj.rbxsyncmassless = bool(entry.get("massless"))
    if "double_sided" in entry:
        obj.rbxsyncdoublesided = bool(entry.get("double_sided"))
    if "transparency" in entry:
        try:
            obj.rbxsynctransparency = max(0.0, min(1.0, float(entry.get("transparency"))))
        except Exception:
            pass
    if "grouped" in entry:
        obj.rbxsyncgrouped = bool(entry.get("grouped"))
    if "group_id" in entry:
        obj.rbxsyncgroupid = str(entry.get("group_id") or "")
    if "group_name" in entry:
        obj.rbxsyncgroupname = clean_name(str(entry.get("group_name") or ""))

    color = entry.get("color")
    roughness = entry.get("roughness")
    metallic = entry.get("metallic")
    if isinstance(color, list) and len(color) >= 3:
        try:
            c = [
                max(0.0, min(1.0, float(color[0]))),
                max(0.0, min(1.0, float(color[1]))),
                max(0.0, min(1.0, float(color[2])))
            ]
            r = max(0.0, min(1.0, float(roughness if roughness is not None else 0.5)))
            m = max(0.0, min(1.0, float(metallic if metallic is not None else 0.0)))
            apply_color_to_material(obj, c, r, m)
        except Exception:
            pass

    return True


def apply_feedback_queue():
    queue = runtime.get("feedback_queue", [])
    if not queue:
        return False

    changed = False
    applied = 0

    for entry in queue:
        if apply_feedback_entry(entry):
            changed = True
            applied += 1

    runtime["feedback_queue"] = []
    runtime["state"]["stats"]["last_feedback_count"] = applied
    runtime["state"]["stats"]["last_feedback_time"] = time.time()
    return changed


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ping":
            self.respond({"ok": True, "running": runtime["running"]})
            return
        if self.path == "/sync":
            self.respond(runtime["state"])
            return
        self.respond({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        if self.path == "/feedback":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8")
                data = json.loads(body)
                entries = data.get("objects", [])
                if not isinstance(entries, list):
                    self.respond({"ok": False, "error": "objects must be a list"}, 400)
                    return
                runtime["feedback_queue"].extend(entries)
                self.respond({"ok": True, "count": len(entries)})
                return
            except Exception as e:
                self.respond({"ok": False, "error": str(e)}, 400)
                return

        self.respond({"ok": False, "error": "not found"}, 404)

    def respond(self, data, code=200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def server_loop():
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
        runtime["server"] = server
        print("Roblox Live Sync server started on %s:%s" % (HOST, PORT))
        server.serve_forever()
    except Exception as e:
        print("Roblox Live Sync server error:", e)
    finally:
        runtime["server"] = None


def stop_runtime():
    runtime["running"] = False
    server = runtime.get("server")
    if server:
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass
    runtime["server"] = None
    runtime["server_thread"] = None
    print("Roblox Live Sync stopped")


def start_runtime():
    if runtime["running"]:
        return

    old_runtime = bpy.app.driver_namespace.get(NSKEY)
    if old_runtime and "stop" in old_runtime:
        try:
            old_runtime["stop"]()
        except Exception:
            pass

    runtime["running"] = True
    runtime["state"] = {
        "ok": True,
        "revision": 0,
        "objects": {},
        "removed": [],
        "stats": {
            "object_count": 0,
            "mesh_count": 0,
            "tri_count": 0,
            "last_feedback_count": 0,
            "last_feedback_time": 0.0
        }
    }
    runtime["feedback_queue"] = []
    runtime["last_mesh_hash"] = {}
    runtime["last_mesh_time"] = {}
    runtime["last_transform_hash"] = {}
    runtime["last_seen_ids"] = set()
    runtime["server"] = None

    bpy.app.driver_namespace[NSKEY] = {"stop": stop_runtime}

    thread = threading.Thread(target=server_loop, daemon=True)
    runtime["server_thread"] = thread
    thread.start()

    if not runtime["timer_registered"]:
        bpy.app.timers.register(update_state, first_interval=0.1)
        runtime["timer_registered"] = True

    print("Roblox Live Sync runtime started")


def update_state():
    if not runtime["running"]:
        runtime["timer_registered"] = False
        return None

    feedback_changed = apply_feedback_queue()

    state = runtime["state"]
    used_ids = set()
    current_ids = set()
    removed = []
    changed = feedback_changed
    now = time.time()
    tri_count_total = 0
    mesh_count_total = 0

    for obj in scene_syncable_objects():
        obj_id = ensure_sync_id(obj, used_ids)
        current_ids.add(obj_id)

        payload = get_object_payload(obj)
        transform_hash = json.dumps(payload, sort_keys=True, separators=(",", ":"))

        if obj_id not in state["objects"]:
            state["objects"][obj_id] = {
                "id": obj_id,
                "object_type": payload["object_type"],
                "name": payload["name"],
                "position": payload["position"],
                "basis_x": payload["basis_x"],
                "basis_y": payload["basis_y"],
                "basis_z": payload["basis_z"],
                "visible": payload["visible"],
                "transform_revision": 0,
                "mesh_revision": 0,
                "verts": [],
                "tris": [],
                "tri_normals": []
            }
            runtime["last_transform_hash"][obj_id] = None
            runtime["last_mesh_hash"][obj_id] = None
            runtime["last_mesh_time"][obj_id] = 0.0

        obj_state = state["objects"][obj_id]

        suppress_until = float(obj.get("__rbxsyncfeedbackuntil", 0.0))
        allow_transform_push = now >= suppress_until

        if runtime["last_transform_hash"].get(obj_id) != transform_hash:
            for key, value in payload.items():
                obj_state[key] = value
            if allow_transform_push:
                obj_state["transform_revision"] += 1
                changed = True
            runtime["last_transform_hash"][obj_id] = transform_hash

        if now - runtime["last_mesh_time"].get(obj_id, 0.0) >= MESH_INTERVAL:
            runtime["last_mesh_time"][obj_id] = now
            mesh_data = build_mesh(obj)
            if mesh_data:
                tri_count_total += int(mesh_data.get("tri_count", 0))
                mesh_count_total += 1
                mesh_hash = mesh_data["mesh_hash"]
                if runtime["last_mesh_hash"].get(obj_id) != mesh_hash:
                    obj_state["primitive_type"] = mesh_data["primitive_type"]
                    obj_state["primitive_size"] = mesh_data["primitive_size"]
                    obj_state["verts"] = mesh_data["verts"]
                    obj_state["tris"] = mesh_data["tris"]
                    obj_state["tri_normals"] = mesh_data["tri_normals"]
                    obj_state["mesh_revision"] += 1
                    runtime["last_mesh_hash"][obj_id] = mesh_hash
                    changed = True
            else:
                mesh_count_total += 1
        else:
            if obj_state.get("object_type") == "MESH":
                tri_count_total += len(obj_state.get("tris", []))
                mesh_count_total += 1

    for prev_id in list(runtime["last_seen_ids"]):
        if prev_id not in current_ids:
            removed.append(prev_id)
            changed = True

    for obj_id in list(state["objects"].keys()):
        if obj_id not in current_ids:
            del state["objects"][obj_id]
            runtime["last_transform_hash"].pop(obj_id, None)
            runtime["last_mesh_hash"].pop(obj_id, None)
            runtime["last_mesh_time"].pop(obj_id, None)

    runtime["last_seen_ids"] = current_ids
    state["removed"] = removed
    state["stats"]["object_count"] = len(state["objects"])
    state["stats"]["mesh_count"] = mesh_count_total
    state["stats"]["tri_count"] = tri_count_total

    if changed:
        state["revision"] += 1

    return TIMER_INTERVAL


class RBXSYNC_OT_start_server(bpy.types.Operator):
    bl_idname = "rbxsync.start_server"
    bl_label = "Start Sync"

    def execute(self, context):
        start_runtime()
        return {"FINISHED"}


class RBXSYNC_OT_stop_server(bpy.types.Operator):
    bl_idname = "rbxsync.stop_server"
    bl_label = "Stop Sync"

    def execute(self, context):
        stop_runtime()
        return {"FINISHED"}


class RBXSYNC_OT_wipe_sync_tags(bpy.types.Operator):
    bl_idname = "rbxsync.wipe_sync_tags"
    bl_label = "Wipe Sync Tags"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        for obj in bpy.data.objects:
            if "__robloxsyncid" in obj:
                del obj["__robloxsyncid"]
            if "__rbxsyncfeedbackuntil" in obj:
                del obj["__rbxsyncfeedbackuntil"]
            if hasattr(obj, "rbxsyncgrouped"):
                obj.rbxsyncgrouped = False
                obj.rbxsyncgroupid = ""
                obj.rbxsyncgroupname = ""
        self.report({"INFO"}, "Roblox sync tags wiped")
        return {"FINISHED"}


class RBXSYNC_OT_apply_material_to_selected(bpy.types.Operator):
    bl_idname = "rbxsync.apply_material_to_selected"
    bl_label = "Apply Material To Selected"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        selected = [obj for obj in context.selected_objects if obj.type == "MESH"]
        if not selected:
            self.report({"WARNING"}, "Select mesh objects")
            return {"CANCELLED"}

        material_name = context.scene.rbxsyncscenematerial
        for obj in selected:
            obj.rbxsyncmaterial = material_name

        self.report({"INFO"}, "Applied Roblox material to selected")
        return {"FINISHED"}


class RBXSYNC_OT_group_selected(bpy.types.Operator):
    bl_idname = "rbxsync.group_selected"
    bl_label = "Group Selected"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        selected = [obj for obj in context.selected_objects if obj.type == "MESH"]
        if not selected:
            self.report({"WARNING"}, "Select mesh objects")
            return {"CANCELLED"}

        group_id = new_id()
        group_name = "Group " + clean_name(selected[0].name)

        for obj in selected:
            obj.rbxsyncgrouped = True
            obj.rbxsyncgroupid = group_id
            obj.rbxsyncgroupname = group_name

        self.report({"INFO"}, "Grouped selected")
        return {"FINISHED"}


class RBXSYNC_OT_ungroup_selected(bpy.types.Operator):
    bl_idname = "rbxsync.ungroup_selected"
    bl_label = "Ungroup Selected"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        selected = [obj for obj in context.selected_objects if obj.type == "MESH"]
        if not selected:
            self.report({"WARNING"}, "Select mesh objects")
            return {"CANCELLED"}

        for obj in selected:
            obj.rbxsyncgrouped = False
            obj.rbxsyncgroupid = ""
            obj.rbxsyncgroupname = ""

        self.report({"INFO"}, "Ungrouped selected")
        return {"FINISHED"}


class RBXSYNC_PT_panel(bpy.types.Panel):
    bl_label = "Roblox Sync"
    bl_idname = "RBXSYNC_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Roblox Sync"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        col = layout.column(align=True)

        col.operator("rbxsync.start_server", text="Start Sync")
        col.operator("rbxsync.stop_server", text="Stop Sync")
        col.operator("rbxsync.wipe_sync_tags", text="Wipe Sync Tags")
        col.separator()

        col.operator("rbxsync.group_selected", text="Group Selected")
        col.operator("rbxsync.ungroup_selected", text="Ungroup Selected")
        col.separator()

        col.label(text="Scene Material Preset")
        col.prop(scene, "rbxsyncscenematerial", text="")
        col.operator("rbxsync.apply_material_to_selected", text="Apply Material To Selected")

        obj = context.active_object
        if obj and obj.type == "MESH":
            col.separator()
            col.label(text="Active Object")
            col.prop(obj, "rbxsyncmaterial", text="Roblox Material")
            col.prop(obj, "rbxsyncgrouped", text="Grouped")
            if obj.rbxsyncgrouped:
                col.prop(obj, "rbxsyncgroupname", text="Group Name")
            col.prop(obj, "rbxsyncanchored", text="Anchored")
            col.prop(obj, "rbxsynccancollide", text="CanCollide")
            col.prop(obj, "rbxsynccantouch", text="CanTouch")
            col.prop(obj, "rbxsynccanquery", text="CanQuery")
            col.prop(obj, "rbxsynccastshadow", text="CastShadow")
            col.prop(obj, "rbxsynclocked", text="Locked")
            col.prop(obj, "rbxsyncmassless", text="Massless")
            col.prop(obj, "rbxsyncdoublesided", text="DoubleSided")
            col.prop(obj, "rbxsynctransparency", text="Transparency")


classes = (
    RBXSYNC_OT_start_server,
    RBXSYNC_OT_stop_server,
    RBXSYNC_OT_wipe_sync_tags,
    RBXSYNC_OT_apply_material_to_selected,
    RBXSYNC_OT_group_selected,
    RBXSYNC_OT_ungroup_selected,
    RBXSYNC_PT_panel,
)


def register():
    bpy.types.Object.rbxsyncmaterial = bpy.props.EnumProperty(
        name="Roblox Material",
        items=ROBLOX_MATERIALS,
        default="SmoothPlastic"
    )
    bpy.types.Object.rbxsyncgrouped = bpy.props.BoolProperty(name="Grouped", default=False)
    bpy.types.Object.rbxsyncgroupid = bpy.props.StringProperty(name="Group Id", default="")
    bpy.types.Object.rbxsyncgroupname = bpy.props.StringProperty(name="Group Name", default="")
    bpy.types.Object.rbxsyncanchored = bpy.props.BoolProperty(name="Anchored", default=True)
    bpy.types.Object.rbxsynccancollide = bpy.props.BoolProperty(name="CanCollide", default=False)
    bpy.types.Object.rbxsynccantouch = bpy.props.BoolProperty(name="CanTouch", default=False)
    bpy.types.Object.rbxsynccanquery = bpy.props.BoolProperty(name="CanQuery", default=True)
    bpy.types.Object.rbxsynccastshadow = bpy.props.BoolProperty(name="CastShadow", default=True)
    bpy.types.Object.rbxsynclocked = bpy.props.BoolProperty(name="Locked", default=False)
    bpy.types.Object.rbxsyncmassless = bpy.props.BoolProperty(name="Massless", default=False)
    bpy.types.Object.rbxsyncdoublesided = bpy.props.BoolProperty(name="DoubleSided", default=False)
    bpy.types.Object.rbxsynctransparency = bpy.props.FloatProperty(name="Transparency", default=0.0, min=0.0, max=1.0)

    bpy.types.Scene.rbxsyncscenematerial = bpy.props.EnumProperty(
        name="Roblox Material",
        items=ROBLOX_MATERIALS,
        default="SmoothPlastic"
    )

    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    stop_runtime()

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    object_props = [
        "rbxsyncmaterial",
        "rbxsyncgrouped",
        "rbxsyncgroupid",
        "rbxsyncgroupname",
        "rbxsyncanchored",
        "rbxsynccancollide",
        "rbxsynccantouch",
        "rbxsynccanquery",
        "rbxsynccastshadow",
        "rbxsynclocked",
        "rbxsyncmassless",
        "rbxsyncdoublesided",
        "rbxsynctransparency"
    ]

    for prop in object_props:
        if hasattr(bpy.types.Object, prop):
            delattr(bpy.types.Object, prop)

    if hasattr(bpy.types.Scene, "rbxsyncscenematerial"):
        delattr(bpy.types.Scene, "rbxsyncscenematerial")


try:
    unregister()
except Exception:
    pass

register()
start_runtime()
print("Roblox Live Sync loaded and auto-started")
