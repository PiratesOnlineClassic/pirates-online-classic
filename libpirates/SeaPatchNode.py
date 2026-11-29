import math
import threading
from typing import List
from panda3d.core import PandaNode, NodePath, GeomNode, Geom, GeomVertexData, GeomVertexWriter, GeomVertexRewriter, LPoint3f, LVecBase3f, LVecBase2f, LPoint2f, LVecBase4f, InternalName, GeomVertexArrayFormat, GeomVertexFormat, TransformState, ClockObject, Thread


class SeaPatchNode(PandaNode):
    """
    Node for rendering sea patches with dynamic wave deformation.
    """

    def __init__(self, name: str, root):
        super().__init__(name)
        self.m_root = root
        self.m_want_z = True
        self.m_want_reflect = True
        self.m_want_color = True
        self.m_want_uv = True
        self.m_want_normal = True
        self.m_z_offset = 0.0
        self.m_last_update = 0.0
        self.m_lock = threading.Lock()
        self.m_geoms = []
        self.m_flat_geoms = []

    def setWantZ(self, want_z: bool):
        self.m_want_z = want_z

    def getWantZ(self):
        return self.m_want_z

    def setWantReflect(self, want_reflect: bool):
        self.m_want_reflect = want_reflect

    def getWantReflect(self):
        return self.m_want_reflect

    def setWantColor(self, want_color: bool):
        self.m_want_color = want_color

    def getWantColor(self):
        return self.m_want_color

    def setWantUv(self, want_uv: bool):
        self.m_want_uv = want_uv

    def getWantUv(self):
        return self.m_want_uv

    def setWantNormal(self, want_normal: bool):
        self.m_want_normal = want_normal

    def getWantNormal(self):
        return self.m_want_normal

    def setZOffset(self, offset: float):
        self.m_z_offset = offset

    def getZOffset(self):
        return self.m_z_offset

    def calcReflection(self, normal: LVecBase3f, d: LPoint3f, result: LVecBase3f):
        dot_product = normal.dot(d)
        scaled_normal = normal * 2 * dot_product
        reflected_vector = d - scaled_normal
        reflected_vector.normalize()
        result[0] = reflected_vector[0]
        result[1] = reflected_vector[1]
        result[2] = reflected_vector[2]

    def hasCullCallback(self):
        return True

    def safeToTransform(self):
        return False

    def cullCallback(self, trav, data):
        # NOTE: Panda3D's C++ CullTraverser only ever calls this if
        # PandaNode.set_cull_callback() was called in the node's
        # constructor (it sets an internal "fancy bits" flag checked on
        # every node during cull). That method is protected/unpublished in
        # Panda3D's Python bindings, so a pure-Python PandaNode subclass
        # like this one has no way to call it - this method is therefore
        # NEVER actually invoked by the engine. It's kept here for parity
        # with the original C++ implementation this was ported from. The
        # real per-frame update path is update(), which performs the same
        # computation but is driven by a regular Python task instead (see
        # SeaPatch.camTask).
        with self.m_lock:
            if not (self.m_root and self.m_root.isEnabled()):
                return True

            if not self._shouldUpdate():
                return True

            np = trav.get_scene().get_cull_center()
            if np.is_empty():
                np = trav.get_scene().get_camera_path()

            if np.is_empty():
                return False

            current_thread = trav.get_current_thread()
            node_path = data.get_node_path()
            self._updateGeoms(node_path, np, current_thread)
            return True

    def update(self, node_path: NodePath):
        """
        Recomputes wave-deformed vertex positions/normals/UVs for this
        frame. This is the real update path used at runtime (see the note
        in cullCallback() for why the normal Panda3D cull-callback
        mechanism can't be used from a pure-Python PandaNode subclass).
        Call this once per frame (e.g. from a task), after `node_path`
        (the NodePath wrapping this SeaPatchNode) has been positioned for
        the current frame.
        """
        with self.m_lock:
            if not (self.m_root and self.m_root.isEnabled()):
                return

            if not self._shouldUpdate():
                return

            current_thread = Thread.get_current_thread()
            np = self.m_root.getCenter()
            if np.is_empty():
                np = node_path

            self._updateGeoms(node_path, np, current_thread)

    def _shouldUpdate(self):
        time = ClockObject.get_global_clock().get_frame_time()
        if time == self.m_last_update:
            return False

        self.m_last_update = time
        return True

    def _updateGeoms(self, node_path: NodePath, np: NodePath, current_thread):
        transform = node_path.get_net_transform(current_thread)

        anchor_trans = self.m_root.getAnchor().get_net_transform(current_thread)
        anchor_trans = anchor_trans.invert_compose(transform)
        anchor_mat = anchor_trans.get_mat()

        center_trans = self.m_root.getCenter().get_net_transform(current_thread)
        center_trans = center_trans.invert_compose(transform)
        center_mat = center_trans.get_mat()

        anchor_rel_trans = self.m_root.getAnchor().get_transform(np, current_thread)
        anchor_rel_mat = anchor_rel_trans.get_mat()

        if not self.m_want_reflect:
            # The sea has no reflection texcoords (see saveVertexData), so
            # the generic GeomVertexWriter path is only needed for that.
            state = self.m_root.getFrameState()
            for geom in self.m_flat_geoms:
                if not self._doFlatFast(geom, anchor_mat, center_mat, state):
                    self.doFlat(geom, anchor_mat, center_mat, anchor_rel_mat, current_thread)

            for geom in self.m_geoms:
                if not self._doWaveFast(geom, anchor_mat, center_mat, state):
                    self.doWave(geom, anchor_mat, center_mat, anchor_rel_mat, current_thread)
            return

        for geom in self.m_flat_geoms:
            self.doFlat(geom, anchor_mat, center_mat, anchor_rel_mat, current_thread)

        for geom in self.m_geoms:
            self.doWave(geom, anchor_mat, center_mat, anchor_rel_mat, current_thread)

    def collectGeometry(self):
        self.m_geoms.clear()
        self.m_flat_geoms.clear()
        self.rCollectGeometry(self, False)

        for geom in self.m_flat_geoms:
            self.saveVertexData(geom)

        for geom in self.m_geoms:
            self.saveVertexData(geom)

    def rCollectGeometry(self, node: PandaNode, flat: bool):
        flat = flat or node.get_tag("flat_sea") == "true"

        if node.is_of_type(GeomNode.get_class_type()):
            geom_node = node
            for i in range(geom_node.get_num_geoms()):
                geom = geom_node.modify_geom(i)
                data = geom.modify_vertex_data()

                if flat:
                    self.m_flat_geoms.append(data)
                else:
                    self.m_geoms.append(data)

        for i in range(node.get_num_children()):
            self.rCollectGeometry(node.get_child(i), flat)

    def saveVertexData(self, data: GeomVertexData):
        array = GeomVertexArrayFormat()
        array.add_column(InternalName.get_color(), 4, Geom.NT_float32, Geom.C_color)
        array.add_column(InternalName.get_vertex(), 3, Geom.NT_float32, Geom.C_point)
        array.add_column(InternalName.get_normal(), 3, Geom.NT_float32, Geom.C_vector)
        array.add_column(InternalName.get_texcoord(), 2, Geom.NT_float32, Geom.C_texcoord)

        new_format = GeomVertexFormat()
        new_format.add_array(array)
        registered_format = GeomVertexFormat.register_format(new_format)
        data.set_format(registered_format)

    def doFlat(self, geom: GeomVertexData, anchor_mat, center_mat, anchor_rel_mat, current_thread):
        uv = GeomVertexWriter(geom, "texcoord", current_thread)
        normal = GeomVertexWriter(geom, "normal", current_thread)
        reflect = GeomVertexWriter(geom, "texcoord.reflect", current_thread)
        color = GeomVertexWriter(geom, "color", current_thread)
        reader = GeomVertexRewriter(geom, "vertex", current_thread)

        while not reader.is_at_end():
            vertex = reader.get_data3f()
            transformed_vertex = anchor_mat.xform_point(vertex)

            if self.m_want_z:
                z = self.m_z_offset + self.m_root.getSeaLevel()
                vertex = LPoint3f(vertex[0], vertex[1], z)
                reader.set_data3f(vertex)

            if self.m_want_normal:
                normal.set_data3f(LVecBase3f(0, 0, 1))

            if self.m_want_reflect:
                reflection_point = anchor_rel_mat.xform_point(transformed_vertex)
                up_vector = anchor_rel_mat.xform_vec(LVecBase3f(0, 0, 1))
                reflection_vector = LVecBase3f()
                self.calcReflection(up_vector, reflection_point, reflection_vector)
                reflect.set_data2f(reflection_vector[0] * 0.5 + 0.5, 0.5 - reflection_vector[2] * 0.5)

            if self.m_want_color:
                color.set_data4f(self.m_root.getMidColor())

            if self.m_want_uv:
                center_transformed = center_mat.xform_point(vertex)
                distance_squared = center_transformed.length_squared()
                uv_coords = self.m_root.calcUv(transformed_vertex[0], transformed_vertex[1], distance_squared)
                uv.set_data2f(uv_coords)

    def doWave(self, geom: GeomVertexData, anchor_mat, center_mat, anchor_rel_mat, current_thread):
        uv = GeomVertexWriter(geom, "texcoord", current_thread)
        normal = GeomVertexWriter(geom, "normal", current_thread)
        reflect = GeomVertexWriter(geom, "texcoord.reflect", current_thread)
        color = GeomVertexWriter(geom, "color", current_thread)
        reader = GeomVertexRewriter(geom, "vertex", current_thread)

        while not reader.is_at_end():
            vertex = reader.get_data3f()
            anchor_transformed = anchor_mat.xform_point(vertex)
            center_transformed = center_mat.xform_point(vertex)

            distance_squared = center_transformed.length_squared()
            height = self.m_root.calcHeight(anchor_transformed[0], anchor_transformed[1], distance_squared)

            if self.m_want_z:
                z = self.m_z_offset + height
                vertex = LPoint3f(vertex[0], vertex[1], z)
                reader.set_data3f(vertex)

            if self.m_want_normal or self.m_want_reflect:
                normal_vector = self.m_root.calcNormal(height, anchor_transformed[0], anchor_transformed[1], distance_squared)
                if self.m_want_normal:
                    normal.set_data3f(normal_vector)

                if self.m_want_reflect:
                    reflection_point = anchor_rel_mat.xform_point(anchor_transformed)
                    normal_transformed = anchor_rel_mat.xform_vec(normal_vector)
                    reflection_vector = LVecBase3f()
                    self.calcReflection(normal_transformed, reflection_point, reflection_vector)
                    reflect.set_data2f(reflection_vector[0] * 0.5 + 0.5, 0.5 - reflection_vector[2] * 0.5)

            if self.m_want_color:
                color.set_data4f(self.m_root.calcColor(height, anchor_transformed[0], anchor_transformed[1]))

            if self.m_want_uv:
                uv_coords = self.m_root.calcUv(anchor_transformed[0], anchor_transformed[1], distance_squared)
                uv.set_data2f(uv_coords)
    # Fast path: the same math as doFlat/doWave and SeaPatchRoot's
    # calcHeight/calcNormal/calcUv/calcColor, done on the raw float32 vertex
    # array with the frame's wave parameters resolved once (getFrameState),
    # instead of a GeomVertexWriter call, a few vector allocations and
    # several dict lookups per vertex. It returns False when the vertex
    # layout isn't the one saveVertexData sets up, and the caller then falls
    # back to the generic path.

    def _doFlatFast(self, geom: GeomVertexData, anchor_mat, center_mat, state):
        layout = _getLayout(geom)
        if layout is None:
            return False

        stride, vo, no, co, uo = layout
        num_rows = geom.get_num_rows()
        if not num_rows:
            return True

        view = memoryview(geom.modify_array(0)).cast('B').cast('f')
        try:
            a00, a01, a02, a03 = anchor_mat.get_row(0)
            a10, a11, a12, a13 = anchor_mat.get_row(1)
            a20, a21, a22, a23 = anchor_mat.get_row(2)
            a30, a31, a32, a33 = anchor_mat.get_row(3)
            c00, c01, c02, c03 = center_mat.get_row(0)
            c10, c11, c12, c13 = center_mat.get_row(1)
            c20, c21, c22, c23 = center_mat.get_row(2)
            c30, c31, c32, c33 = center_mat.get_row(3)
            want_z = self.m_want_z
            want_normal = self.m_want_normal
            want_color = self.m_want_color
            want_uv = self.m_want_uv
            flat_z = self.m_z_offset + state['sea_level']
            mid_r, mid_g, mid_b, mid_a = state['mid_color']
            calc_uv = _makeUvFunction(state)
            for i in range(0, num_rows * stride, stride):
                v = i + vo
                x = view[v]
                y = view[v + 1]
                z = view[v + 2]
                ax = x * a00 + y * a10 + z * a20 + a30
                ay = x * a01 + y * a11 + z * a21 + a31
                if want_z:
                    z = view[v + 2] = flat_z
                    # The original rounds through the float32 vertex.
                    z = view[v + 2]

                if want_normal:
                    n = i + no
                    view[n] = 0.0
                    view[n + 1] = 0.0
                    view[n + 2] = 1.0

                if want_color:
                    c = i + co
                    view[c] = mid_r
                    view[c + 1] = mid_g
                    view[c + 2] = mid_b
                    view[c + 3] = mid_a

                if want_uv:
                    cx = x * c00 + y * c10 + z * c20 + c30
                    cy = x * c01 + y * c11 + z * c21 + c31
                    cz = x * c02 + y * c12 + z * c22 + c32
                    u, w = calc_uv(ax, ay, cx * cx + cy * cy + cz * cz)
                    t = i + uo
                    view[t] = u
                    view[t + 1] = w
        finally:
            view.release()
        return True

    def _doWaveFast(self, geom: GeomVertexData, anchor_mat, center_mat, state):
        layout = _getLayout(geom)
        if layout is None:
            return False

        stride, vo, no, co, uo = layout
        num_rows = geom.get_num_rows()
        if not num_rows:
            return True

        view = memoryview(geom.modify_array(0)).cast('B').cast('f')
        try:
            a00, a01, a02, a03 = anchor_mat.get_row(0)
            a10, a11, a12, a13 = anchor_mat.get_row(1)
            a20, a21, a22, a23 = anchor_mat.get_row(2)
            a30, a31, a32, a33 = anchor_mat.get_row(3)
            c00, c01, c02, c03 = center_mat.get_row(0)
            c10, c11, c12, c13 = center_mat.get_row(1)
            c20, c21, c22, c23 = center_mat.get_row(2)
            c30, c31, c32, c33 = center_mat.get_row(3)
            want_z = self.m_want_z
            want_normal = self.m_want_normal
            want_color = self.m_want_color
            want_uv = self.m_want_uv
            z_offset = self.m_z_offset
            calc_height = _makeHeightFunction(state)
            calc_uv = _makeUvFunction(state)
            sea_level = state['sea_level']
            amplitude_scale = state['amplitude_scale']
            low_r, low_g, low_b, low_a = state['low_color']
            high_r, high_g, high_b, high_a = state['high_color']
            diff_r = high_r - low_r
            diff_g = high_g - low_g
            diff_b = high_b - low_b
            diff_a = high_a - low_a
            sqrt = math.sqrt
            for i in range(0, num_rows * stride, stride):
                v = i + vo
                x = view[v]
                y = view[v + 1]
                z = view[v + 2]
                ax = x * a00 + y * a10 + z * a20 + a30
                ay = x * a01 + y * a11 + z * a21 + a31
                cx = x * c00 + y * c10 + z * c20 + c30
                cy = x * c01 + y * c11 + z * c21 + c31
                cz = x * c02 + y * c12 + z * c22 + c32
                dist2 = cx * cx + cy * cy + cz * cz
                height = calc_height(ax, ay, dist2)
                if want_z:
                    view[v + 2] = z_offset + height

                if want_normal:
                    # SeaPatchRoot.calcNormal: the cross product of the
                    # vectors to two nearby points on the surface.
                    dz1 = calc_height(ax - 0.3, ay + 0.2, dist2) - height
                    dz2 = calc_height(ax - 0.3, ay - 0.1, dist2) - height
                    nx = 0.2 * dz2 + 0.1 * dz1
                    ny = 0.3 * (dz2 - dz1)
                    length = sqrt(nx * nx + ny * ny + 0.0081)
                    n = i + no
                    view[n] = nx / length
                    view[n + 1] = ny / length
                    view[n + 2] = 0.09 / length

                if want_color:
                    level = (height - sea_level) * amplitude_scale + 0.5
                    if level <= 0.0:
                        level = 0.0
                    elif level >= 1.0:
                        level = 1.0
                    level = 1.0 - level
                    c = i + co
                    view[c] = low_r + diff_r * level
                    view[c + 1] = low_g + diff_g * level
                    view[c + 2] = low_b + diff_b * level
                    view[c + 3] = low_a + diff_a * level

                if want_uv:
                    u, w = calc_uv(ax, ay, dist2)
                    t = i + uo
                    view[t] = u
                    view[t + 1] = w
        finally:
            view.release()
        return True


_layoutCache = {}


def _getLayout(data: GeomVertexData):
    """(stride, vertex, normal, color, texcoord) offsets in floats into the
    single float32 array saveVertexData gives the sea's vertex data, or None
    for any other layout."""
    fmt = data.get_format()
    try:
        return _layoutCache[fmt]
    except KeyError:
        pass

    layout = None
    if fmt.get_num_arrays() == 1:
        array = fmt.get_array(0)
        offsets = []
        for name, components in ((InternalName.get_vertex(), 3),
                                 (InternalName.get_normal(), 3),
                                 (InternalName.get_color(), 4),
                                 (InternalName.get_texcoord(), 2)):
            column = array.get_column(name)
            if (column is None or column.get_numeric_type() != Geom.NT_float32
                    or column.get_num_components() != components
                    or column.get_start() % 4):
                break
            offsets.append(column.get_start() // 4)
        else:
            if array.get_stride() % 4 == 0:
                layout = (array.get_stride() // 4,) + tuple(offsets)

    _layoutCache[fmt] = layout
    return layout


def _makeHeightFunction(state):
    """SeaPatchRoot.calcHeight for the current frame."""
    sea_level = state['sea_level']
    animate = state['animate_height']
    radius = state['radius']
    radius2 = state['radius2']
    threshold = state['threshold']
    threshold2 = state['threshold2']
    waves = state['z_waves']
    wells = state['wells']
    noise = state['noise'].noise
    sin = math.sin
    sqrt = math.sqrt

    def calcHeight(x, y, dist2):
        if not animate or not radius2 > dist2:
            return sea_level

        well_scale = 1.0
        for px, py, a, b, c in wells:
            dy = y - py
            dx = x - px
            distance2 = dy * dy + dx * dx
            if b < distance2:
                continue
            if a > distance2:
                return sea_level
            ratio = (distance2 - a) / c
            if ratio < well_scale:
                well_scale = ratio

        if not well_scale:
            return sea_level

        offset = 0.0
        for is_noise, dx, dy, phase, length, amplitude, choppy in waves:
            if is_noise:
                value = noise(x / length, y / length, phase)
            else:
                value = sin(dx * x + dy * y + phase) * 0.5 + 0.5
            if choppy > 1:
                value = pow(value, choppy)
            offset += (value - 0.5) * amplitude

        if threshold2 < dist2:
            offset -= (sqrt(dist2 + 0.001) - threshold) * offset / (radius - threshold)
        return sea_level + offset * well_scale

    return calcHeight


def _makeUvFunction(state):
    """SeaPatchRoot.calcUv for the current frame."""
    scale_u, scale_v = state['uv_scale']
    offset_u, offset_v = state['uv_offset']
    animate = state['animate_uv']
    radius2 = state['radius2']
    waves = state['uv_waves']
    noise = state['noise'].noise
    sin = math.sin

    def calcUv(x, y, dist2):
        u = x / scale_u + offset_u
        v = y / scale_v + offset_v
        if animate and radius2 > dist2:
            for is_noise, dx, dy, phase, length, amplitude, choppy, is_u in waves:
                if is_noise:
                    value = noise(x / length, y / length, phase)
                else:
                    value = sin(dx * x + dy * y + phase) * 0.5 + 0.5
                if is_u:
                    u += amplitude * value
                else:
                    v += amplitude * value
        return u, v

    return calcUv
