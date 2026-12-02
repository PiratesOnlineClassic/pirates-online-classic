from direct.directnotify.DirectNotifyGlobal import directNotify
from direct.filter.FilterManager import FilterManager
from direct.showbase.DirectObject import DirectObject
from panda3d.core import Shader, Texture


VERTEX_SHADER = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
attribute vec4 p3d_Vertex;
attribute vec2 p3d_MultiTexCoord0;
varying vec2 uv;

void main() {
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
    uv = p3d_MultiTexCoord0;
}
"""

BRIGHT_SHADER = """
#version 120
uniform sampler2D scene;
varying vec2 uv;

vec3 bright(vec2 pos) {
    vec3 color = texture2D(scene, pos).rgb;
    float light = dot(color, vec3(0.2126, 0.7152, 0.0722));
    return max(color - 0.55, 0.0) * smoothstep(0.55, 0.8, light);
}

void main() {
    vec2 dx = dFdx(uv);
    vec3 color = bright(uv) * 0.227;
    color += (bright(uv + dx * 1.3846) + bright(uv - dx * 1.3846)) * 0.316;
    color += (bright(uv + dx * 3.2307) + bright(uv - dx * 3.2307)) * 0.0705;
    gl_FragColor = vec4(color, 1.0);
}
"""

COMPOSITE_SHADER = """
#version 120
uniform sampler2D p3d_Texture0;
uniform sampler2D bloom;
varying vec2 uv;

float luminance(vec3 color) {
    return dot(color, vec3(0.2126, 0.7152, 0.0722));
}

void main() {
    vec2 dx = dFdx(uv);
    vec2 dy = dFdy(uv);
    vec4 center = texture2D(p3d_Texture0, uv);
    vec3 left = texture2D(p3d_Texture0, uv - dx).rgb;
    vec3 right = texture2D(p3d_Texture0, uv + dx).rgb;
    vec3 down = texture2D(p3d_Texture0, uv - dy).rgb;
    vec3 up = texture2D(p3d_Texture0, uv + dy).rgb;

    float center_luma = luminance(center.rgb);
    float min_luma = min(center_luma, min(min(luminance(left), luminance(right)),
                                           min(luminance(down), luminance(up))));
    float max_luma = max(center_luma, max(max(luminance(left), luminance(right)),
                                           max(luminance(down), luminance(up))));
    float edge = smoothstep(0.08, 0.30, max_luma - min_luma);
    vec3 color = mix(center.rgb, (left + right + down + up) * 0.25, edge * 0.12);

    float light = luminance(color);
    color = clamp(vec3(light) + (color - vec3(light)) * 1.12, 0.0, 1.0);
    color += 0.25 * (color - 0.5) * color * (1.0 - color);
    float warm = smoothstep(0.5, 0.9, light);
    float cool = 1.0 - smoothstep(0.1, 0.55, light);
    color *= vec3(1.0) + warm * vec3(0.06, 0.025, -0.025)
                       + cool * vec3(-0.025, 0.0, 0.045);

    vec2 blur_step = dy * 4.0;
    vec3 glow = texture2D(bloom, uv).rgb * 0.227;
    glow += (texture2D(bloom, uv + blur_step * 1.3846).rgb +
             texture2D(bloom, uv - blur_step * 1.3846).rgb) * 0.316;
    glow += (texture2D(bloom, uv + blur_step * 3.2307).rgb +
             texture2D(bloom, uv - blur_step * 3.2307).rgb) * 0.0705;
    float headroom = 1.0 - clamp(max(color.r, max(color.g, color.b)), 0.0, 1.0);
    color += min(glow * 0.35, vec3(0.09)) * headroom * 2.0;
    gl_FragColor = vec4(color, center.a);
}
"""


class EnhancedScene(DirectObject):
    notify = directNotify.newCategory('EnhancedScene')

    def __init__(self, base):
        self.base = base
        self.manager = None
        self.quad = None
        self.brightQuad = None
        self.enabled = base.config.GetBool('want-enhanced-shaders', False)
        if self.enabled:
            self.accept('close_main_window', self.suspend)
            self.resume()

    def resume(self):
        if not self.enabled or self.manager is not None:
            return False
        base = self.base
        if base.options and not base.options.shader:
            return False
        if not base.config.GetBool('want-shaders', True):
            return False
        if getattr(base, 'hdr', None):
            self.notify.warning('Enhanced shaders are unavailable while HDR is active.')
            return False
        if not base.win or not base.win.getGsg() or not base.win.getGsg().getSupportsGlsl():
            self.notify.warning('Enhanced shaders require GLSL support.')
            return False

        brightShader = Shader.make(Shader.SL_GLSL, VERTEX_SHADER, BRIGHT_SHADER)
        compositeShader = Shader.make(Shader.SL_GLSL, VERTEX_SHADER, COMPOSITE_SHADER)
        if brightShader is None or compositeShader is None:
            self.notify.warning('Could not create enhanced scene shader.')
            return False

        self.manager = FilterManager(base.win, base.cam)
        scene = Texture('enhanced-scene')
        scene.setWrapU(Texture.WMClamp)
        scene.setWrapV(Texture.WMClamp)
        self.quad = self.manager.renderSceneInto(colortex=scene)
        if self.quad is None:
            self.notify.warning('Could not create enhanced scene buffer.')
            self.suspend()
            return False

        bloom = Texture('enhanced-bloom')
        bloom.setWrapU(Texture.WMClamp)
        bloom.setWrapV(Texture.WMClamp)
        bloom.setMinfilter(Texture.FTLinear)
        bloom.setMagfilter(Texture.FTLinear)
        self.brightQuad = self.manager.renderQuadInto(
            name='enhanced-bright', div=4, align=4, colortex=bloom)
        if self.brightQuad is None:
            self.notify.warning('Could not create enhanced highlight buffer.')
            self.suspend()
            return False

        self.brightQuad.setShader(brightShader)
        self.brightQuad.setShaderInput('scene', scene)
        self.quad.setColor(1, 1, 1, 1)
        self.quad.setShader(compositeShader)
        self.quad.setShaderInput('bloom', bloom)
        self.notify.info('Enhanced scene shaders enabled.')
        return True

    def suspend(self):
        if self.manager is not None:
            self.manager.cleanup()
            self.manager.ignoreAll()
            self.manager = None
        if self.brightQuad is not None:
            self.brightQuad.removeNode()
            self.brightQuad = None
        if self.quad is not None:
            self.quad.removeNode()
            self.quad = None

    def cleanup(self):
        self.ignoreAll()
        self.suspend()
        self.enabled = False
