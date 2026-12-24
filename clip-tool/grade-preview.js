// The source video and the encoder's RGB cube stay on the graphics device between passes.
function createGradeRenderer(canvas) {
  const gl = canvas.getContext("webgl2", {alpha:false, antialias:false, depth:false, stencil:false,
    preserveDrawingBuffer:true, failIfMajorPerformanceCaveat:true});
  if (!gl || gl.isContextLost()) return null;
  const maxSize = gl.getParameter(gl.MAX_TEXTURE_SIZE);

  const vertex = `#version 300 es
    out vec2 uv;
    void main() {
      uv = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
      gl_Position = vec4(uv * 2.0 - 1.0, 0.0, 1.0);
    }`;
  const fragment = `#version 300 es
    precision highp float;
    precision highp sampler3D;
    in vec2 uv;
    out vec4 pixel;
    uniform sampler2D image;
    const vec3 luma = vec3(.2126,.7152,.0722);
  `;
  const kernel = `
    uniform int radius;
    float weight(int k) {
      int i=abs(k);
      if (radius==1) return i==0 ? 0.5 : 0.25;
      return (i==0 ? 20.0 : i==1 ? 15.0 : i==2 ? 6.0 : 1.0)/64.0;
    }`;
  const resources = [];
  function program(code, names) {
    const p = gl.createProgram();
    resources.push(p);
    for (const [type,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment+code]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader,source); gl.compileShader(shader);
      gl.attachShader(p,shader); gl.deleteShader(shader);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p,gl.LINK_STATUS)) throw Error("Color preview shader unavailable");
    return {p, ...Object.fromEntries(names.map(name=>[name,gl.getUniformLocation(p,name)]))};
  }
  let grade, horizontal, unsharp;
  try {
    grade = program(`
      uniform sampler3D cube;
      void main() {
        vec3 color = texture(image,uv).rgb;
        pixel = vec4(texture(cube,(color*32.0+0.5)/33.0).rgb,1.0);
      }`, ["cube"]);
    horizontal = program(kernel+`
      void main() {
        float stepX=1.0/float(textureSize(image,0).x), sum=0.0;
        for(int i=-3;i<=3;i++) if(abs(i)<=radius)
          sum += weight(i)*dot(texture(image,uv+vec2(float(i)*stepX,0)).rgb,luma);
        float packedValue = clamp(sum,0.0,1.0)*255.0;
        pixel = vec4(floor(packedValue)/255.0, fract(packedValue), 0, 1);
      }`, ["radius"]);
    unsharp = program(kernel+`
      uniform sampler2D blurred;
      uniform float amount;
      void main() {
        vec3 color=texture(image,uv).rgb;
        float stepY=1.0/float(textureSize(image,0).y), sum=0.0;
        for(int i=-3;i<=3;i++) if(abs(i)<=radius)
          sum += weight(i)*dot(texture(blurred,uv+vec2(0,float(i)*stepY)).rg,vec2(1.0,1.0/255.0));
        pixel=vec4(color+amount*(dot(color,luma)-sum),1.0);
      }`, ["radius","amount","blurred"]);
  } catch {
    resources.forEach(p=>gl.deleteProgram(p));
    return null;
  }

  function texture(target, filter) {
    const tex = gl.createTexture();
    gl.bindTexture(target,tex);
    gl.texParameteri(target,gl.TEXTURE_MIN_FILTER,filter);
    gl.texParameteri(target,gl.TEXTURE_MAG_FILTER,filter);
    for (const axis of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T]) gl.texParameteri(target,axis,gl.CLAMP_TO_EDGE);
    if (target===gl.TEXTURE_3D) gl.texParameteri(target,gl.TEXTURE_WRAP_R,gl.CLAMP_TO_EDGE);
    return tex;
  }
  const source = texture(gl.TEXTURE_2D,gl.LINEAR);
  const cubes = new Map(), surfaces = [];
  let width = 0, height = 0, uploaded = null;
  gl.disable(gl.DITHER);
  function cubeFor(table) {
    let tex = cubes.get(table);
    if (tex) return tex;
    if (cubes.size>=4) {
      const [old,handle]=cubes.entries().next().value;
      gl.deleteTexture(handle); cubes.delete(old);
    }
    tex=texture(gl.TEXTURE_3D,gl.LINEAR);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);
    gl.texImage3D(gl.TEXTURE_3D,0,gl.RGB8,33,33,33,0,gl.RGB,gl.UNSIGNED_BYTE,table);
    cubes.set(table,tex);
    return tex;
  }
  function surface(index) {
    let s=surfaces[index];
    if (!s) {
      s=surfaces[index]={tex:texture(gl.TEXTURE_2D,gl.NEAREST), fb:gl.createFramebuffer()};
    }
    if (s.w!==width || s.h!==height) {
      gl.bindTexture(gl.TEXTURE_2D,s.tex);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA8,width,height,0,gl.RGBA,gl.UNSIGNED_BYTE,null);
      gl.bindFramebuffer(gl.FRAMEBUFFER,s.fb);
      gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,s.tex,0);
      if (gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE) throw Error("Color preview surface unavailable");
      s.w=width; s.h=height;
    }
    return s;
  }
  function draw(pass, input, target) {
    gl.useProgram(pass.p);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D,input);
    gl.bindFramebuffer(gl.FRAMEBUFFER,target?.fb || null);
    gl.drawArrays(gl.TRIANGLES,0,3);
  }
  return function render(src,table,cfg,w,h,frame) {
    if (gl.isContextLost() || src.videoWidth>maxSize || src.videoHeight>maxSize) return null;
    if (width!==w || height!==h) {
      canvas.width=width=w; canvas.height=height=h; gl.viewport(0,0,w,h);
    }
    gl.activeTexture(gl.TEXTURE0);
    if (!uploaded || uploaded.src!==src || uploaded.url!==src.currentSrc || uploaded.frame!==frame ||
        uploaded.w!==src.videoWidth || uploaded.h!==src.videoHeight) {
      gl.bindTexture(gl.TEXTURE_2D,source);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);
      const newSource=!uploaded || uploaded.src!==src || uploaded.url!==src.currentSrc ||
        uploaded.w!==src.videoWidth || uploaded.h!==src.videoHeight;
      if (newSource) {
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,src);
        if (gl.getError()!==gl.NO_ERROR) return null;
      } else {
        gl.texSubImage2D(gl.TEXTURE_2D,0,0,0,gl.RGBA,gl.UNSIGNED_BYTE,src);
      }
      uploaded={src,url:src.currentSrc,frame,w:src.videoWidth,h:src.videoHeight};
    }
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_3D,cubeFor(table));
    gl.useProgram(grade.p); gl.uniform1i(grade.cube,1);
    const passes = [[1,cfg.sharpen],[3,cfg.detail]].filter(([,n])=>n);
    gl.activeTexture(gl.TEXTURE0);
    let color = passes.length ? surface(0) : null;
    draw(grade,source,color);
    for (const [i,[radius,strength]] of passes.entries()) {
      const blur = surface(1);
      gl.useProgram(horizontal.p); gl.uniform1i(horizontal.radius,radius);
      draw(horizontal,color.tex,blur);
      const output = i+1===passes.length ? null : surface(2);
      gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D,blur.tex);
      gl.useProgram(unsharp.p);
      gl.uniform1i(unsharp.blurred,1); gl.uniform1i(unsharp.radius,radius); gl.uniform1f(unsharp.amount,strength/100);
      draw(unsharp,color.tex,output);
      color=output;
    }
    return canvas;
  };
}
