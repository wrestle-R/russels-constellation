import * as THREE from "three";

export const portraitDistance = 2.7;

// Solid and points share one projected area estimate. Where a set of
// samples is compressed or stretched, integrate part of its energy into
// the finer, surface-locked grains. The result is (coverage, opacity).
export const coverageShader = `
      uniform float size, density;
      float widePoint() { return smoothstep(1.6,2.6,size); }
      // Folded or compressed particles are integrated by the material.
      vec2 contribution(vec3 n,vec3 N,vec3 V,vec3 p){
        vec3 ray=normalize(vec3(0.,0.,${portraitDistance})-p);
        float a=max(.003,dot(n,ray));
        float b=max(.003,dot(N,V));
        float ratio=b/a;
        float aspect=min(ratio,1./ratio);
        float quality=smoothstep(.60,.965,aspect);
        // A tilted grid is anisotropic even if its area stays the same.
        vec3 backRay=V*normalMatrix;
        float stretch=length((backRay-ray)/max(.25,a));
        quality*=1.-.86*smoothstep(.032,.51,stretch);
        // Integrate sub-pixel samples into the finer grains.
        quality*=1.-.04*widePoint();
        quality*=mix(1.,.62,smoothstep(1.76,3.1,density*2.6/max(1.,size/1.60)));

        // At small sizes the 2D portrait deliberately overlaps its dots.
        // Preserve their opacity at the minimum screen-space diameter.
        float footprint=min(1.,size/(2.6*density));
        float mass=footprint*footprint/ratio;
        float energy=min(1.,mass)*quality;
        return vec2(energy,energy/mass);
      }
`;

export function createParticles(
  data: ArrayBuffer,
  size: THREE.IUniform<number>,
  density: THREE.IUniform<number>,
) {
  // The optional particle buffer in the glTF scene contains positions in
  // metres, packed normals with sampling phase, and sRGB + seed.
  const n = data.byteLength / 20;
  if (!Number.isInteger(n) || !n)
    throw Error("Invalid portrait particle buffer");
  const xyz = new Float32Array(data, 0, 3 * n);
  const norm = new Int8Array(data, 12 * n, 4 * n);
  const col = new Uint8Array(data, 16 * n, 4 * n);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(xyz, 3));
  geometry.setAttribute("surface", new THREE.BufferAttribute(norm, 4, true));
  geometry.setAttribute("pigment", new THREE.BufferAttribute(col, 4, true));
  const material = new THREE.ShaderMaterial({
    transparent: true,
    depthTest: true,
    depthWrite: false,
    uniforms: { size, density },
    vertexShader: `
      attribute vec4 surface, pigment;
      varying vec3 shade;
      varying float opacity, diameter, extent, soft;
      varying vec2 fleckOffset;
      ${coverageShader}

      void main(){
        vec4 eye=modelViewMatrix*vec4(position,1.);
        vec3 n=normalize(surface.xyz);
        vec3 v=normalize(-eye.xyz);
        vec3 N=normalMatrix*n;
        float value=dot(pigment.rgb,vec3(.2126,.7152,.0722));
        float keep=step(pigment.a,.85+max(0.,value-.45)*.18);
        opacity=keep*contribution(n,N,v,position).y;
        gl_Position=projectionMatrix*eye;
        // A fraction of a millimetre of depth bias lets the dot's edge
        // clear its own triangle while the frame still hides the eye.
        gl_Position.z-=.00055*gl_Position.w;
        // At one projected cell per pixel, the source's regular sampling
        // beats against the display. Spread its subpixel coverage inside
        // the point sprite without moving the 3D centre or its depth.
        float phase=round(surface.w*127.)+112.;
        vec2 jitter=vec2(mod(phase,15.),floor(phase/15.))-7.;
        float aliasing=1.-smoothstep(.10,.24,abs(2.1*density-1.));
        fleckOffset=.05*jitter*density*aliasing;
        diameter=size*(.85+pigment.a*.25);
        soft=widePoint();
        // When grains take over from the original samples, narrow each
        // fading dot instead of losing its bright centre. Keep the product
        // of its projected area and opacity constant during the transition.
        float aperture=1.-.8*(1.-soft*.5)*(1.-opacity)*min(1.,density*2.6/size);
        diameter*=sqrt(aperture);
        opacity/=aperture;
        extent=diameter*(1.+.16*soft)+2.*max(abs(fleckOffset.x),abs(fleckOffset.y));
        gl_PointSize=extent;
        shade=pow(pigment.rgb,vec3(.9))*1.3;
      }`,
    fragmentShader: `
      varying vec3 shade;
      varying float opacity, diameter, extent, soft;
      varying vec2 fleckOffset;
      void main() {
        if(opacity<.001)discard;
        vec2 delta=(gl_PointCoord-.5)*extent-fleckOffset;
        float r=length(delta)*2./diameter;
        // At high DPI the 2D renderer resamples its canvas. Spread a little
        // of the bright core into the edge here, keeping the true centres.
        float a=mix(.3,.04,soft), b=mix(.92,1.16,soft);
        if(r>b)discard;
        gl_FragColor=vec4(shade,(1.-smoothstep(a,b,r))*opacity*(1.-.065*soft));
      }`,
  });
  return new THREE.Points(geometry, material);
}
