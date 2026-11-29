package com.camtrackvr.phonehmd

import android.graphics.SurfaceTexture
import android.opengl.GLES11Ext
import android.opengl.GLES20
import android.opengl.GLSurfaceView
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10
import kotlin.math.max

/**
 * Side-by-side stereo renderer with adjustable lens pre-distortion.
 *
 * The decoder delivers one H.264 frame that contains both eyes horizontally
 * (left half = left eye, right half = right eye). The same layout is produced
 * by the PC test sender today and is the expected layout of the future
 * SteamVR compositor capture.
 *
 * Lens pre-distortion is applied per eye: for every output pixel the shader
 * samples the source farther from the center using
 * `r * (1 + k1*r^2 + k2*r^4)`. Positive k1/k2 compensate the barrel
 * distortion of the G06 lenses; zoom compensates the resulting shrink.
 */
class StereoRenderer(
    private val onSurfaceReady: (SurfaceTexture) -> Unit,
) : GLSurfaceView.Renderer {

    @Volatile
    var separation = DEFAULT_SEPARATION
        private set

    /** First radial lens coefficient (k1). */
    @Volatile
    var distortionK1 = DEFAULT_DISTORTION_K1
        private set

    /** Second radial lens coefficient (k2). */
    @Volatile
    var distortionK2 = 0f
        private set

    /** Sampling zoom; values above 1 magnify the image. */
    @Volatile
    var zoom = 1f
        private set

    @Volatile
    private var videoMode = false

    @Volatile
    private var hasVideoFrame = false

    @Volatile
    private var imageAspect = DEFAULT_IMAGE_ASPECT

    @Volatile
    var surfaceTexture: SurfaceTexture? = null
        private set

    @Volatile
    private var newVideoFrame = false

    private var program = 0
    private var viewportLocation = 0
    private var eyeLocation = 0
    private var separationLocation = 0
    private var k1Location = 0
    private var k2Location = 0
    private var zoomLocation = 0
    private var videoTextureLocation = 0
    private var videoEnabledLocation = 0
    private var imageAspectLocation = 0
    private var textureMatrixLocation = 0

    private var videoTextureId = 0
    private var width = 1
    private var height = 1
    private lateinit var vertices: FloatBuffer
    private val textureMatrix = FloatArray(16)

    val isVideoVisible: Boolean
        get() = videoMode && hasVideoFrame

    fun adjustSeparation(delta: Float) {
        separation = (separation + delta).coerceIn(0f, 0.12f)
    }

    fun adjustDistortion(delta: Float) {
        distortionK1 = (distortionK1 + delta).coerceIn(-0.45f, 0.9f)
    }

    fun adjustZoom(delta: Float) {
        zoom = (zoom + delta).coerceIn(0.5f, 2.5f)
    }

    fun resetOptics() {
        separation = DEFAULT_SEPARATION
        distortionK1 = DEFAULT_DISTORTION_K1
        distortionK2 = 0f
        zoom = 1f
    }

    fun setVideoMode(enabled: Boolean) {
        videoMode = enabled
        if (enabled) hasVideoFrame = false
    }

    /** Update the per-eye source aspect ratio from the decoder output format. */
    fun setVideoSize(sourceWidth: Int, sourceHeight: Int) {
        if (sourceWidth <= 0 || sourceHeight <= 0) return
        // The stream is side by side, so one eye is half of the frame width.
        imageAspect = (sourceWidth / 2f) / sourceHeight
    }

    override fun onSurfaceCreated(gl: GL10?, config: EGLConfig?) {
        GLES20.glClearColor(0f, 0f, 0f, 1f)

        val vertexShader = compileShader(GLES20.GL_VERTEX_SHADER, VERTEX_SHADER)
        val fragmentShader = compileShader(GLES20.GL_FRAGMENT_SHADER, FRAGMENT_SHADER)
        program = GLES20.glCreateProgram().also {
            GLES20.glAttachShader(it, vertexShader)
            GLES20.glAttachShader(it, fragmentShader)
            GLES20.glLinkProgram(it)
            val status = IntArray(1)
            GLES20.glGetProgramiv(it, GLES20.GL_LINK_STATUS, status, 0)
            check(status[0] == GLES20.GL_TRUE) {
                "OpenGL link failed: ${GLES20.glGetProgramInfoLog(it)}"
            }
        }
        GLES20.glDeleteShader(vertexShader)
        GLES20.glDeleteShader(fragmentShader)

        viewportLocation = GLES20.glGetUniformLocation(program, "u_viewport")
        eyeLocation = GLES20.glGetUniformLocation(program, "u_eye")
        separationLocation = GLES20.glGetUniformLocation(program, "u_separation")
        k1Location = GLES20.glGetUniformLocation(program, "u_k1")
        k2Location = GLES20.glGetUniformLocation(program, "u_k2")
        zoomLocation = GLES20.glGetUniformLocation(program, "u_zoom")
        videoTextureLocation = GLES20.glGetUniformLocation(program, "u_video")
        videoEnabledLocation = GLES20.glGetUniformLocation(program, "u_video_enabled")
        imageAspectLocation = GLES20.glGetUniformLocation(program, "u_image_aspect")
        textureMatrixLocation = GLES20.glGetUniformLocation(program, "u_tex_matrix")

        val textureNames = IntArray(1)
        GLES20.glGenTextures(1, textureNames, 0)
        videoTextureId = textureNames[0]
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, videoTextureId)
        GLES20.glTexParameteri(
            GLES11Ext.GL_TEXTURE_EXTERNAL_OES,
            GLES20.GL_TEXTURE_MIN_FILTER,
            GLES20.GL_LINEAR,
        )
        GLES20.glTexParameteri(
            GLES11Ext.GL_TEXTURE_EXTERNAL_OES,
            GLES20.GL_TEXTURE_MAG_FILTER,
            GLES20.GL_LINEAR,
        )
        GLES20.glTexParameteri(
            GLES11Ext.GL_TEXTURE_EXTERNAL_OES,
            GLES20.GL_TEXTURE_WRAP_S,
            GLES20.GL_CLAMP_TO_EDGE,
        )
        GLES20.glTexParameteri(
            GLES11Ext.GL_TEXTURE_EXTERNAL_OES,
            GLES20.GL_TEXTURE_WRAP_T,
            GLES20.GL_CLAMP_TO_EDGE,
        )

        val surface = SurfaceTexture(videoTextureId).apply {
            setDefaultBufferSize(DEFAULT_VIDEO_WIDTH, DEFAULT_VIDEO_HEIGHT)
            setOnFrameAvailableListener { newVideoFrame = true }
        }
        surfaceTexture = surface
        hasVideoFrame = false
        onSurfaceReady(surface)

        vertices = ByteBuffer.allocateDirect(8 * 4)
            .order(ByteOrder.nativeOrder())
            .asFloatBuffer()
            .apply {
                put(floatArrayOf(-1f, -1f, 1f, -1f, -1f, 1f, 1f, 1f))
                position(0)
            }
    }

    override fun onSurfaceChanged(gl: GL10?, width: Int, height: Int) {
        this.width = max(width, 1)
        this.height = max(height, 1)
    }

    override fun onDrawFrame(gl: GL10?) {
        GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT)

        val texture = surfaceTexture
        var showVideo = videoMode && hasVideoFrame
        if (showVideo && texture != null && newVideoFrame) {
            try {
                texture.updateTexImage()
                texture.getTransformMatrix(textureMatrix)
                newVideoFrame = false
                hasVideoFrame = true
            } catch (_: RuntimeException) {
                showVideo = false
            }
        } else if (texture != null && newVideoFrame && !videoMode) {
            // Keep the producer draining while the pattern is displayed.
            try {
                texture.updateTexImage()
                newVideoFrame = false
            } catch (_: RuntimeException) {
            }
        }

        GLES20.glUseProgram(program)
        GLES20.glEnableVertexAttribArray(0)
        GLES20.glVertexAttribPointer(0, 2, GLES20.GL_FLOAT, false, 0, vertices)
        GLES20.glUniform2f(viewportLocation, width / 2f, height.toFloat())
        GLES20.glUniform1f(separationLocation, separation)
        GLES20.glUniform1f(k1Location, distortionK1)
        GLES20.glUniform1f(k2Location, distortionK2)
        GLES20.glUniform1f(zoomLocation, zoom)
        GLES20.glUniform1i(videoEnabledLocation, if (showVideo) 1 else 0)
        GLES20.glUniform1i(videoTextureLocation, 0)
        GLES20.glUniform1f(imageAspectLocation, imageAspect)
        GLES20.glUniformMatrix4fv(textureMatrixLocation, 1, false, textureMatrix, 0)
        GLES20.glActiveTexture(GLES20.GL_TEXTURE0)
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, videoTextureId)

        val half = width / 2
        for (eye in 0..1) {
            GLES20.glViewport(
                if (eye == 0) 0 else half,
                0,
                if (eye == 0) half else width - half,
                height,
            )
            GLES20.glUniform1f(eyeLocation, eye.toFloat())
            GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)
        }
        GLES20.glDisableVertexAttribArray(0)
    }

    private fun compileShader(type: Int, source: String): Int {
        val shader = GLES20.glCreateShader(type)
        GLES20.glShaderSource(shader, source)
        GLES20.glCompileShader(shader)
        val status = IntArray(1)
        GLES20.glGetShaderiv(shader, GLES20.GL_COMPILE_STATUS, status, 0)
        check(status[0] == GLES20.GL_TRUE) {
            "OpenGL shader failed: ${GLES20.glGetShaderInfoLog(shader)}"
        }
        return shader
    }

    companion object {
        private const val DEFAULT_VIDEO_WIDTH = 1920
        private const val DEFAULT_VIDEO_HEIGHT = 900
        private const val DEFAULT_IMAGE_ASPECT = (DEFAULT_VIDEO_WIDTH / 2f) / DEFAULT_VIDEO_HEIGHT
        private const val DEFAULT_SEPARATION = 0.045f
        private const val DEFAULT_DISTORTION_K1 = 0.15f

        private const val VERTEX_SHADER = """
            attribute vec2 a_position;
            varying vec2 v_screen;
            void main() {
                gl_Position = vec4(a_position, 0.0, 1.0);
                v_screen = a_position * 0.5 + 0.5;
            }
        """

        private const val FRAGMENT_SHADER = """
            #extension GL_OES_EGL_image_external : require
            precision mediump float;
            varying vec2 v_screen;
            uniform vec2 u_viewport;
            uniform float u_eye;
            uniform float u_separation;
            uniform float u_k1;
            uniform float u_k2;
            uniform float u_zoom;
            uniform samplerExternalOES u_video;
            uniform int u_video_enabled;
            uniform float u_image_aspect;
            uniform mat4 u_tex_matrix;

            void main() {
                vec2 p = (v_screen - 0.5) * 2.0;
                p /= max(u_zoom, 0.2);
                float r2 = dot(p, p);
                vec2 warped = p * (1.0 + u_k1 * r2 + u_k2 * r2 * r2);
                vec2 uv = warped * 0.5 + 0.5;

                if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) {
                    gl_FragColor = vec4(0.0, 0.0, 0.0, 1.0);
                    return;
                }

                if (u_video_enabled == 1) {
                    float viewAspect = u_viewport.x / u_viewport.y;
                    if (viewAspect > u_image_aspect) {
                        uv.x = (uv.x - 0.5) * (u_image_aspect / viewAspect) + 0.5;
                    } else {
                        uv.y = (uv.y - 0.5) * (viewAspect / u_image_aspect) + 0.5;
                    }
                    uv.x += u_eye < 0.5 ? u_separation : -u_separation;
                    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) {
                        gl_FragColor = vec4(0.0, 0.0, 0.0, 1.0);
                        return;
                    }
                    uv.x = u_eye < 0.5 ? uv.x * 0.5 : 0.5 + uv.x * 0.5;
                    uv = (u_tex_matrix * vec4(uv, 0.0, 1.0)).xy;
                    gl_FragColor = texture2D(u_video, uv);
                    return;
                }

                vec2 cells = uv * vec2(10.0, 8.0);
                vec2 edge = abs(fract(cells) - 0.5);
                float line = 1.0 - step(0.025, min(edge.x, edge.y));
                float majorX = 1.0 - step(0.03, abs(fract(uv.x * 10.0) - 0.5));
                float majorY = 1.0 - step(0.03, abs(fract(uv.y * 8.0) - 0.5));
                vec3 tint = u_eye < 0.5 ? vec3(1.0, 0.18, 0.12) : vec3(0.15, 0.72, 1.0);
                vec3 color = vec3(0.025, 0.035, 0.055) + line * vec3(0.14, 0.17, 0.21);
                color += max(majorX, majorY) * vec3(0.15, 0.17, 0.20);
                vec2 target = vec2(0.5 + (u_eye < 0.5 ? u_separation : -u_separation), 0.5);
                float radius = length(uv - target);
                float ring = 1.0 - step(0.006, abs(radius - 0.075));
                float crosshair = 1.0 - step(0.004, min(abs(uv.x - target.x), abs(uv.y - target.y)));
                float center = 1.0 - step(0.014, radius);
                color = mix(color, tint, max(ring, crosshair) * 0.95);
                color = mix(color, vec3(1.0), center);
                gl_FragColor = vec4(color, 1.0);
            }
        """
    }
}
