import {
  dotCoverage,
  portraitDetail,
  portraitDisplayPositions,
} from "../../lib/portrait-detail";
import * as THREE from "three";

export const portraitDistance = 2.7;
export const pointShare = 0.22;

// Both the frontal point samples and the grains on the rigid surface use
// the same diffuse colour at a given position. Keep luminance independent
// so a moving light changes relief without bleaching the pigment.
export const pigmentShader = `
      // Local lens window over the eye openings, clear of the frame.
      float eyeWindow(vec3 p) {
        vec2 d=abs(vec2(abs(p.x-7.)-146.,p.y+35.));
        return (1.-smoothstep(56.,121.,d.x))*(1.-smoothstep(26.,83.,d.y))*smoothstep(256.,328.,p.z);
      }
      // Limit the key light to the brow and nose, away from the frame.
      float keyArea(vec3 p) {
        float brow=smoothstep(54.,122.,p.y)*(1.-smoothstep(212.,285.,p.y));
        float nose=(1.-smoothstep(32.,78.,abs(p.x-7.)))*smoothstep(357.,425.,p.z);
        return max(brow*smoothstep(120.,282.,p.z),nose);
      }
      float browLightGain(vec3 p) {
        float brow=smoothstep(48.,124.,p.y)*(1.-smoothstep(212.,286.,p.y));
        float facing=smoothstep(128.,280.,p.z)*(1.-smoothstep(145.,258.,abs(p.x)));
        // The brow faces the softbox at level pitch and falls into
        // the shadow of the hair when the head tilts forward.
        float pitch=normalMatrix[1].z;
        float key=.084-.19*smoothstep(.014,.29,pitch);
        key-=.125*smoothstep(.10,.46,-pitch);
        return 1.+key*brow*facing;
      }
      vec3 tintAt(vec3 p) {
        float neck=smoothstep(334.,485.,-p.y);
        float nose=smoothstep(344.,448.,p.z)*(1.-smoothstep(162.,246.,-p.y));
        float brow=smoothstep(46.,132.,p.y)*smoothstep(122.,301.,p.z);
        float hair=max(smoothstep(243.,382.,p.y),
          smoothstep(-186.,13.,p.y)*(1.-smoothstep(-263.,143.,p.z)));
        float mouth=smoothstep(210.,313.,-p.y)*(1.-neck);
        vec3 tint=mix(vec3(1.,.691,.476),vec3(1.,.722,.525),max(brow,nose));
        tint=mix(tint,vec3(1.,.702,.62),mouth);
        tint=mix(tint,vec3(1.,.694,.49),neck);
        return mix(tint,vec3(1.,.925,.872),hair);
      }
      vec3 tintLight(vec3 c,vec3 tint,float strength) {
        const vec3 luma=vec3(.299,.587,.114);
        return mix(c,tint*dot(c,luma)/dot(tint,luma),strength);
      }
      float pointOverlap(){
        return clamp(size/(2.6*density)-1.,0.,1.);
      }
`;

// Solid and points share one projected area estimate. Where a set of
// samples is compressed or stretched, integrate part of its energy into
// the finer, surface-locked grains. The result is (coverage, opacity).
export const coverageShader = `
      uniform float size, density, zoomFilter;
      // The original sampling grid is reliable until its rays diverge from
      // the camera or zoom separates the dots beyond their native footprint.
      float sampleWeight(vec3 p, vec3 V) {
        vec3 ray=normalize(vec3(0.,0.,${portraitDistance})-p);
        float drift=length(V*normalMatrix-ray);
        // Keep the sculpted brow light and the silhouette. The source
        // carries the expression and glasses, not the overhead reflection.
        vec3 q=p/.0002;
        float face=(1.-smoothstep(94.,132.,q.y))*smoothstep(-585.,-449.,q.y)*
          (1.-smoothstep(317.,410.,abs(q.x)))*smoothstep(-85.,89.,q.z);
        float ratio=2.6*density/size;
        float resolved=smoothstep(.72,.98,ratio)*(1.-smoothstep(1.,1.42,ratio));
        return face*resolved*(1.-smoothstep(0.,.36,drift))*
          (1.-smoothstep(.0,.28,zoomFilter));
      }
      float widePoint() { return smoothstep(1.6,2.6,size); }
      // Folded or compressed particles are integrated by the material.
      vec2 contribution(vec3 n,vec3 N,vec3 V,vec3 p){
        vec3 ray=normalize(vec3(0.,0.,${portraitDistance})-p);
        float a=max(.003,dot(n,ray));
        float b=max(.003,dot(N,V));
        float ratio=b/a;
        float aspect=min(ratio,1./ratio);
        float quality=smoothstep(.465,.894,aspect);
        // A tilted grid is anisotropic even if its area stays the same.
        vec3 backRay=V*normalMatrix;
        float stretch=length((backRay-ray)/max(.25,a));
        quality*=1.-.92*smoothstep(.12,.85,stretch);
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

export type DiagnosticPass = "constant" | "unlit" | "solid" | null;

// Keep the same soft highlight curve as the projected dots give way to
// surface grain. The cheek and brow masks stop short of the glasses.
export const skinResponse = `
      // The source dots can clip to white while the underlying grain
      // still has colour. Give both the same warm highlight shoulder.
      vec3 skinChroma(vec3 rgb, float strength) {
        const vec3 luma=vec3(.299,.587,.114);
        float y=dot(rgb,luma);
        vec3 tint=mix(vec3(1.,.746,.574),vec3(1.,.89,.785),smoothstep(.38,.92,y));
        vec3 target=tint*min(1.,y/dot(tint,luma));
        return mix(rgb,target,strength*smoothstep(.075,.24,y));
      }
      vec3 finishSkin(vec3 c, vec3 p) {
        float face=smoothstep(156.,288.,p.z)*(1.-smoothstep(252.,322.,abs(p.x)));
        float brow=smoothstep(64.,115.,p.y)*(1.-smoothstep(210.,303.,p.y));
        float cheek=smoothstep(128.,174.,-p.y)*(1.-smoothstep(215.,293.,-p.y));
        float nose=smoothstep(375.,429.,p.z)*(1.-smoothstep(21.,53.,abs(p.x-7.)));
        float mask=face*max(nose,max(brow,cheek));
        float y=dot(c,vec3(.299,.587,.114));
        float highlight=smoothstep(.36,.80,y);
        float gain=.085*smoothstep(.13,.34,y)*(1.-highlight)-.105*highlight;
        return mix(c,min(vec3(1.),c*(1.+gain)),mask);
      }
`;

export function particleGeometry(data: ArrayBuffer) {
  // The optional particle buffer in the glTF scene contains positions in
  // metres, packed normals with sampling phase, and sRGB + seed.
  const n = data.byteLength / 20;
  if (!Number.isInteger(n) || !n)
    throw Error("Invalid portrait particle buffer");
  const xyz = new Float32Array(data, 0, 3 * n);
  const norm = new Int8Array(data, 12 * n, 4 * n);
  const col = new Uint8Array(data, 16 * n, 4 * n);
  // Recover the source coordinates used by portrait_surface.py. Apply the
  // same sub-cell distribution and local contrast as the flat portrait,
  // then bind those offsets back to the sample depth on the rotating head.
  const positions = new Float32Array(3 * n);
  const colors = new Float32Array(3 * n);
  const span = 0.0002 * 1395 * 0.96;
  for (let i = 0; i < n; i++) {
    const j = 3 * i;
    const scale = span * (1 - xyz[j + 2] / portraitDistance);
    positions[j] = xyz[j] / scale;
    positions[j + 1] = xyz[j + 1] / scale;
    for (let c = 0; c < 3; c++) colors[j + c] = col[4 * i + c] / 255;
  }
  const display = portraitDisplayPositions(positions, 1230, 1278);
  const gain = portraitDetail(positions, colors, 1230, 1278);
  for (let i = 0; i < n; i++) {
    const j = 3 * i;
    const scale = span * (1 - xyz[j + 2] / portraitDistance);
    display[j] = (display[j] - positions[j]) * scale;
    display[j + 1] = (display[j + 1] - positions[j + 1]) * scale;
    display[j + 2] = gain[i];
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("detail", new THREE.BufferAttribute(display, 3));
  geometry.setAttribute("position", new THREE.BufferAttribute(xyz, 3));
  geometry.setAttribute("surface", new THREE.BufferAttribute(norm, 4, true));
  geometry.setAttribute("pigment", new THREE.BufferAttribute(col, 4, true));
  return geometry;
}

export function createParticles(
  data: ArrayBuffer,
  size: THREE.IUniform<number>,
  density: THREE.IUniform<number>,
  zoomFilter: THREE.IUniform<number>,
  pass: DiagnosticPass = null,
) {
  const geometry = particleGeometry(data);
  const material = new THREE.ShaderMaterial({
    transparent: true,
    depthTest: true,
    depthWrite: false,
    uniforms: { size, density, zoomFilter },
    vertexShader: `
      attribute vec4 surface, pigment;
      attribute vec3 detail;
      varying float nativeWeight;
      varying vec3 shade;
      varying float opacity, diameter, extent, soft, core;
      varying vec2 fleckOffset;
      ${coverageShader}
      ${pigmentShader}
      ${skinResponse}

      void main(){
        vec4 eye=modelViewMatrix*vec4(position,1.);
        vec3 n=normalize(surface.xyz);
        vec3 v=normalize(-eye.xyz);
        vec3 N=normalMatrix*n;
        float value=dot(pigment.rgb,vec3(.2126,.7152,.0722));
        float keep=step(pigment.a,.85+max(0.,value-.45)*.18);
        opacity=keep*contribution(n,N,v,position).y;
        opacity*=1.-.94*eyeWindow(position/.0002);
        nativeWeight=sampleWeight(position,v);
        eye.xyz+=mat3(modelViewMatrix)*vec3(detail.xy,0.)*nativeWeight;
        gl_Position=projectionMatrix*eye;
        if(max(opacity,keep*nativeWeight)<.001){gl_Position.z=2.*gl_Position.w;gl_PointSize=1.;return;}
        // A fraction of a millimetre of depth bias lets the dot's edge
        // clear its own triangle while the frame still hides the eye.
        gl_Position.z-=.00055*gl_Position.w;
        // At one projected cell per pixel, the source's regular sampling
        // beats against the display. Spread its subpixel coverage inside
        // the point sprite without moving the 3D centre or its depth.
        float phase=round(surface.w*127.)+112.;
        vec2 jitter=vec2(mod(phase,15.),floor(phase/15.))-7.;
        float aliasing=1.-smoothstep(1.08,1.66,2.1*density);
        fleckOffset=.05*jitter*density*aliasing;
        // Integrate the wider footprint when a screen pixel spans
        // multiple cells. Keep the individual centres fixed.
        float overlap=pointOverlap();
        diameter=size*(.85+pigment.a*.25)*(1.+.115*overlap);
        soft=widePoint();
        // When grains take over from the original samples, narrow each
        // fading dot instead of losing its bright centre. Keep the product
        // of its projected area and opacity constant during the transition.
        float aperture=1.-.8*(1.-soft*.18)*(1.-opacity)*min(1.,density*2.6/size);
        core=(1.-opacity)*(1.-smoothstep(1.,1.23,2.6*density/size));
        float magnified=smoothstep(1.2,2.5,2.6*density/size);
        diameter*=sqrt(aperture)*(1.+magnified*mix(.024,-.03,soft));
        opacity/=aperture;
        extent=max(2.,diameter*(1.+.16*soft))+2.*max(abs(fleckOffset.x),abs(fleckOffset.y));
        shade=pow(pigment.rgb,vec3(.9))*1.3;
        // Preserve the original highlight tint before display clipping.
        float hot=smoothstep(.86,1.26,shade.r)*smoothstep(.065,.22,shade.r-shade.b);
        shade.gb*=1.-hot*vec2(.079,.048);
        // Keep the colour of the original dots when their cores saturate.
        // The scalp and headphones can retain neutral highlights. Skin and
        // the smoked glass need a warmer shoulder in the same lighting.
        float skin=smoothstep(.014,.055,position.z)*(1.-smoothstep(.054,.080,position.y));
        // Bound the frontal projection by the frame and earcup silhouettes.
        // Keep the frame, amber coating and the dark pupils independent.
        vec3 q=position/.0002;
        float farSide=smoothstep(302.,359.,abs(q.x));
        float glass=smoothstep(244.,323.,q.z)*(1.-smoothstep(79.,117.,abs(q.y)))*
          smoothstep(23.,68.,abs(q.x))*(1.-farSide);
        float hair=smoothstep(235.,378.,q.y);
        float isFace=max(skin,smoothstep(299.,474.,-q.y))*(1.-farSide);
        vec3 tint=mix(tintAt(q),vec3(1.,.914,.847),hair);
        tint=mix(tint,vec3(1.,.643,.426),glass);
        float dye=mix(.61*isFace,.33,glass);
        shade=tintLight(shade,tint,max(dye,.28*hair));
        float small=smoothstep(1.35,1.76,size)*(1.-smoothstep(1.9,2.5,size));
        float subpixel=1.-smoothstep(.84,1.22,size);
        float crown=smoothstep(.047,.085,position.y);
        // Restore the energy lost to sprite filtering at small sizes.
        // The two terms meet continuously as the grains separate.
        float crowding=overlap*(1.-subpixel);
        shade*=1.+.029*small+.253*crowding+.355*subpixel-.060*crown;
        shade*=1.+isFace*(1.-glass)*(.022*(1.-soft)+.009)*(1.-overlap);
        shade*=1.-.072*farSide*(1.-crown);
        shade/=max(1.,max(shade.r,max(shade.g,shade.b))/1.16);
        float glint=smoothstep(.54,.90,shade.g)*skin;
        // A little extra coverage for the bright centres at high DPI
        // avoids turning the highlights into isolated single pixels.
        opacity*=1.+.048*soft;
        vec3 peak=vec3(1.,.81,.62);
        shade=mix(shade,min(shade,peak),glint);
        // Match the tint of the bright source samples to the exposed
        // surface without changing their luminance as the head turns.
        shade=tintLight(shade,vec3(1.,.81,.66),.38*glint*(1.-glass));
        // Compress the high end as a unit so clipping doesn't wash out the tint.
        float shoulder=max(0.,shade.r-.67);
        shade*=1.-(.43*isFace+.41*farSide)*(shoulder*shoulder)/(shade.r+.001);
        float bronze=isFace*smoothstep(.12,.36,shade.r)*(1.-smoothstep(.44,.72,shade.r));
        shade*=1.+bronze*vec3(.061,.032,-.012);
        float key=keyArea(q)*isFace*(1.-glass)*smoothstep(.25,.68,shade.r);
        // Recover light lost to small sprite footprints on standard DPI.
        float fill=(1.-soft)*(1.-subpixel)*(1.-overlap);
        shade*=1.+.052*fill*isFace*(1.-glass)*(1.-glint);
        shade+=key*vec3(.073,.079,.081)*(1.+.5*fill)*(1.-smoothstep(.93,1.12,shade.r));
        shade*=mix(1.,browLightGain(q),1.-smoothstep(.76,1.,shade.r));
        // Foreshortening brings adjacent samples closer. Keep the brighter
        // key-light samples distinct from their diffuse neighbours.
        float oblique=smoothstep(.04,.55,abs(normalMatrix[0].z));
        float sheen=keyArea(q)*isFace*(1.-glass);
        shade*=1.+.13*oblique*sheen*(smoothstep(.36,.75,shade.r)-.43);
        shade=tintLight(shade,vec3(1.,.91,.81),.29*sheen*glint);
        float bridge=smoothstep(366.,429.,q.z)*(1.-smoothstep(21.,65.,abs(q.x-7.)));
        shade=tintLight(shade,vec3(1.,.94,.87),.42*bridge*smoothstep(.49,.83,shade.r));
        float forward=smoothstep(.86,.99,normalMatrix[2].z)*
          (1.-smoothstep(.04,.28,abs(normalMatrix[1].z)));
        shade*=1.+forward*sheen*vec3(.115,.069,.018)*(1.-smoothstep(.73,1.,shade.r));
        shade=tintLight(shade,vec3(1.,.765,.565),forward*sheen*.34);
        float ivory=isFace*(1.-glass)*smoothstep(.54,.79,shade.r);
        shade=tintLight(shade,vec3(1.,.86,.73),ivory*.18);
        float cheek=smoothstep(55.,130.,abs(q.x-7.))*smoothstep(210.,322.,q.z)*
          smoothstep(63.,123.,-q.y)*(1.-smoothstep(205.,275.,-q.y));
        shade*=1.+cheek*vec3(.092,.039,-.023)*(1.-glint);
        float hotCore=max(0.,dot(shade,vec3(.299,.587,.114))-.72);
        shade/=1.+magnified*max(bridge,glass)*hotCore*.94;
        shade+=ivory*vec3(.021,.024,.022)*(1.-smoothstep(.82,1.,shade.r));
        // Roll off only the hottest samples under the overhead light.
        float overhead=smoothstep(.12,.54,normalMatrix[1].z);
        shade/=1.+max(0.,shade.r-.81)*(.23*(1.-soft)+.38*overhead);
        // At low magnification the boundary ring of the cut projects into
        // fewer pixels than the side of the neck. Integrate its overlap.
        float edge=smoothstep(.092,.119,-position.y-.34*position.z);
        opacity*=1.-.36*edge*max(overlap,subpixel);
        // The surface supplies the same grain head-on and in profile.
        // Preserve the fine reflections on the frames and amber coating.
        float rim=(1.-smoothstep(120.,154.,abs(q.y+34.)))*
          smoothstep(252.,324.,q.z)*(1.-smoothstep(305.,345.,abs(q.x-7.)));
        opacity*=mix(${pointShare},1.,rim*(1.-smoothstep(419.,448.,q.z)));
        shade=finishSkin(shade,q);
        shade=mix(shade,pow(pigment.rgb*detail.z,vec3(.9))*1.3,nativeWeight);
        // Below the bridge, the tip projects in front of the lenses.
        // Keep the coating, frame and eye samples outside the correction.
        float tip=smoothstep(424.,453.,q.z)*smoothstep(48.,78.,-q.y)*
          (1.-smoothstep(26.,64.,abs(q.x-7.)));
        shade=skinChroma(shade,.72*tip);
        opacity=mix(opacity,keep,nativeWeight);
        // Resolve bright, oversampled flecks over a wider footprint. Keep
        // integrated opacity stable as the sprite spans more pixels.
        float spread=1.+.36*nativeWeight*smoothstep(1.7,2.4,size);
        diameter=mix(diameter,size*(.85+pigment.a*.25),nativeWeight)*spread;
        opacity/=spread*spread;
        fleckOffset*=1.-nativeWeight;
        extent=mix(extent,max(2.,diameter),nativeWeight);
        gl_PointSize=extent;
        ${pass === "constant" ? "shade=vec3(1.);" : pass === "unlit" ? "shade=pigment.rgb;" : ""}
      }`,
    fragmentShader: `
      varying vec3 shade;
      varying float opacity, nativeWeight, extent, soft, core;
      ${dotCoverage}
      varying vec2 fleckOffset;
      void main() {
        if(opacity<.001)discard;
        vec2 delta=(gl_PointCoord-.5)*extent-fleckOffset;
        float r=length(delta)*2./diameter;
        // At high DPI the 2D renderer resamples its canvas. Spread a little
        // of the bright core into the edge here, keeping the true centres.
        float a=mix(.3,.04,soft), b=mix(.92,1.19,soft);
        float sprite=1.-smoothstep(a+.16*core,b-.134*core,r);
        float aa=(1.-smoothstep(1.75,2.32,diameter))*mix(.97,0.68,smoothstep(1.3,1.74,diameter));
        float radius=0.89*clamp(sqrt(diameter/1.55),.90,1.12)*(1.-.30*core);
        float w=max(0.,1.-dot(delta,delta)/(radius*radius));
        float integrated=w*w*(.62+.38*w)*diameter*diameter*0.31582/(radius*radius);
        gl_FragColor=vec4(shade,mix(mix(sprite,integrated,aa)*(1.-.109*soft),coverage(),nativeWeight)*opacity);
      }`,
  });
  return new THREE.Points(geometry, material);
}
