import * as THREE from "three";
import { dotCoverage } from "../../lib/portrait-detail";
import { particleGeometry, portraitDistance } from "../face/particles";
import type * as original from "../face/particles";
import type * as finish from "../face/stipple";
import { carryPigment } from "./pigment";
import { rootCoverage } from "./scalp";

// Both passes integrate the same patch of the rigid surface. The first
// return value replaces diffuse coverage, the second weights a single dot.
// At a grazing angle the projected area collapses before the dot disappears.
const footprint = `
  uniform float size, density;
  // The source cutout ends at the front of the neck. Its last few samples
  // have no corresponding skin on the sloped underside of the bust.
  float neckDepth(vec3 p) {
    return -p.y-.34*(p.z+153.);
  }
  float neckWeight(vec3 p) {
    return smoothstep(262.,420.,neckDepth(p))*smoothstep(230.,370.,-p.y)*
      (1.-smoothstep(106.,219.,p.z));
  }
  vec2 footprint(vec3 p, vec3 n, vec3 view) {
    vec3 from=normalize(vec3(0.,0.,${portraitDistance})-p);
    vec3 to=view*normalMatrix;
    float a=dot(n,from), b=dot(n,to);
    float ratio=max(.01,b)/max(.01,a);
    float angular=length(to-from);
    float facing=smoothstep(.02,.35,min(a,b));
    float anisotropy=min(ratio,1./ratio);
    float confidence=mix(1.,facing*smoothstep(.13,.85,anisotropy),
      smoothstep(0.,.56,angular))*(1.-smoothstep(.15,1.27,angular));
    float pitch=2.6*density/size;
    float energy=min(1.,pitch*pitch)/ratio;
    vec3 q=p/.0002;
    // Both the attached samples and their share of the surface must fade
    // together. The edge of the cut belongs entirely to the mesh.
    float cut=neckWeight(q)*smoothstep(410.,518.,neckDepth(q));
    float mass=.94*confidence*min(1.,energy)*(1.-cut);
    return vec2(mass,mass/energy);
  }
`;

export const createParticles: typeof original.createParticles = (
  data,
  size,
  density,
) =>
  new THREE.Points(
    particleGeometry(data),
    new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      uniforms: { size, density },
      vertexShader: `
      attribute vec4 surface, pigment;
      attribute vec3 detail;
      varying vec3 ink;
      varying float diameter, opacity;
      ${footprint}
      void main(){
        vec3 p=position+vec3(detail.xy,0.);
        vec4 eye=modelViewMatrix*vec4(p,1.);
        float light=dot(pigment.rgb,vec3(.2126,.7152,.0722));
        float keep=step(pigment.a,.85+max(0.,light-.45)*.18);
        opacity=keep*footprint(p,normalize(surface.xyz),normalize(-eye.xyz)).y;
        diameter=size*(.85+.25*pigment.a);
        // Keep the source sample's depth. Bias just enough to clear its
        // triangle, so the far cheek still vanishes behind the bridge.
        gl_Position=projectionMatrix*eye;
        gl_Position.z-=.00045*gl_Position.w;
        gl_PointSize=max(2.,diameter);
        ink=pow(pigment.rgb*detail.z,vec3(.9))*1.3;
        // Preserve hue in the bright forehead flecks.
        ink/=max(1.,ink.r/1.13);
        if(opacity<.001)gl_Position.z=2.*gl_Position.w;
      }`,
      fragmentShader: `
      varying vec3 ink;
      varying float opacity;
      ${dotCoverage}
      void main(){gl_FragColor=vec4(ink,opacity*coverage());}`,
    }),
  );

export const stipple: typeof finish.stipple = (
  mesh,
  tile,
  layers,
  size,
  density,
  zoomFilter,
) => {
  const name = mesh.name;
  const hair = name === "Curls";
  const lens = name === "Amber_lenses";
  const audio = mesh.userData.part === "headphones";
  const frame = mesh.userData.part === "glasses" && !lens;
  const skin = name === "Head" || name === "Stubble";
  if (skin) carryPigment(mesh.geometry);
  const curls = name === "Head" && mesh.parent?.getObjectByName("Curls");
  const scalp =
    curls instanceof THREE.Mesh && curls.geometry.hasAttribute("_flow");
  if (scalp)
    mesh.geometry.setAttribute(
      "rootCoverage",
      rootCoverage(mesh.geometry, curls.geometry),
    );
  return new THREE.ShaderMaterial({
    vertexColors: true,
    defines: {
      ...(skin ? { SKIN: 1 } : {}),
      ...(scalp ? { SCALP: 1 } : {}),
      ...(hair ? { CURL: 1 } : {}),
      ...(lens ? { LENS: 1 } : {}),
      ...(frame ? { RIM: 1 } : {}),
      ...(audio ? { AUDIO: 1 } : {}),
      ...(name === "Ear_cushions" ? { PAD: 1 } : {}),
      ...(name === "Stubble" ? { BEARD: 1 } : {}),
    },
    uniforms: { tile: { value: tile }, layers, size, density, zoomFilter },
    vertexShader: `
      attribute vec4 _pigment, _fill, _bounce;
      #ifdef SKIN
        attribute vec4 transport;
      #endif
      #ifdef SCALP
        attribute float rootCoverage;
        varying float roots;
      #endif
      #ifdef CURL
        attribute vec4 _flow;
        varying vec4 strand;
      #endif
      varying vec3 local, axis, eyeDir, normalEye, tone;
      varying float mass;
      ${footprint}
      void main(){
        vec4 eye=modelViewMatrix*vec4(position,1.);
        gl_Position=projectionMatrix*eye;
        local=position/.044;
        axis=normal;
        normalEye=normalMatrix*normal;
        eyeDir=normalize(-eye.xyz);
        vec3 d=vec3(normalMatrix[0].z,normalMatrix[1].z,normalMatrix[2].z);
        vec4 first=vec4(d,1.73205*d.x*d.y);
        vec4 second=vec4(1.73205*d.y*d.z,1.73205*d.z*d.x,
          .866025*(d.x*d.x-d.y*d.y),1.5*d.z*d.z-.5);
        float fill=(dot(first,_fill)+dot(second,_bounce))*(127./765.);
        float key=dot(normalEye,normalize(vec3(-.45,.8,.75)));
        vec3 base=pow(color.rgb,vec3(.45455));
        vec3 photo=_pigment.rgb;
        float seen=_pigment.a;
        #ifdef SKIN
          float trust=smoothstep(.025,.54,transport.a);
          vec3 carried=transport.rgb/max(.025,transport.a);
          photo=mix(carried,photo,seen);
          seen=max(seen,.72*trust);
        #endif
        // Mean tone of the original dots over the charcoal background.
        vec3 dye=.039+.37*min(vec3(1.08),1.3*pow(photo,vec3(.9)));
        vec3 fitted=base*(.56+.10*key)+fill*.77;
        #ifdef SKIN
          fitted=mix(fitted,vec3(dot(fitted,vec3(.28,.59,.13))),.13);
          fitted*=vec3(.98,1.01,1.06);
          #ifdef BEARD
            fitted*=.85;
          #endif
        #endif
        #ifdef CURL
          strand=vec4(normalMatrix*_flow.xyz,_flow.w);
          float body=dot(base,vec3(.27,.6,.13));
          // Use the shared lock direction for shine. Individual tubes
          // should stay dark even when their fitted samples hit the sky.
          fitted=vec3(.98,.97,1.)*(.052+.12*body+.08*fill);
          dye=vec3(.98,.97,1.)*min(.145,dot(dye,vec3(.3,.6,.1)));
          seen*=.45;
        #endif
        #ifdef AUDIO
          // The soft pads and the outer shell share graphite pigment.
          // Keep broad illumination instead of baking creases into metal.
          float graphite=dot(base,vec3(.3,.6,.1));
          fitted=vec3(.96,.98,1.03)*(.087+.225*graphite+.12*fill+.031*key);
          dye=vec3(.96,.98,1.03)*min(.22,dot(dye,vec3(.3,.6,.1)));
          seen*=.32;
        #endif
        float relief=dot(normalEye,normalize(vec3(-.45,.8,.75)))-
                     dot(normal,normalize(vec3(-.45,.8,.75)));
        tone=mix(fitted,dye*(1.+.17*relief),.84*seen);
        #ifdef SKIN
          vec3 q=position/.0002;
          // Colour hidden behind the hair, glasses and nostrils comes
          // from the fitted mesh. Keep its shading but bound colour casts
          // against the nearby skin instead of copying accessory pigment.
          float luma=max(.0,dot(tone,vec3(.299,.587,.114)));
          float warmth=smoothstep(.085,.285,luma);
          vec3 tint=mix(vec3(1.06,.98,.94),vec3(1.24,.94,.73),warmth);
          float occlusion=1.-smoothstep(.02,.85,_pigment.a);
          float chroma=max(abs(tone.r-tone.g),abs(tone.g-tone.b));
          float stray=smoothstep(.055,.19,chroma-.25*luma);
          vec3 diffuse=tint*min(luma,.325+.055*key);
          tone=mix(tone,diffuse,max(.83*occlusion,.96*stray));
          #ifndef BEARD
            // The frontal photograph barely sees into the two recesses.
            // Follow the fitted alar wings in local space, so the septum
            // keeps its light when the nose is seen from underneath.
            float wing=abs(q.x-5.)-46.;
            vec2 opening=vec2(wing/22.,(q.z-439.+.68*wing-.042*q.x)/20.);
            float radius=length(opening);
            float basePlane=smoothstep(136.,154.,-q.y)*(1.-smoothstep(187.,204.,-q.y));
            float recess=basePlane*(1.-smoothstep(.61,1.18,radius));
            float lip=basePlane*exp(-pow(abs(radius-1.24)/.24,2.));
            tone=tone*(1.-.84*recess)+vec3(.043,.029,.022)*lip;
            // Continue the jaw shadow into the neck. Both depth and the
            // surface normal follow the inclined cut as the head rotates.
            float drop=neckDepth(q);
            float side=smoothstep(282.,470.,drop);
            float under=smoothstep(.08,.88,dot(normal,normalize(vec3(0.,-1.,-.34))));
            // A broad bounce from below softens the bevel. Extend the
            // contact shadow past the stubble before it meets the throat.
            float edge=smoothstep(404.,625.,drop);
            float jaw=smoothstep(-135.,57.,q.z)*(1.-side);
            float shade=(.69+.31*side-.17*jaw)*(.94+.15*key);
            shade*=1.-edge*(.17+.15*under);
            vec3 throat=vec3(.365,.266,.211)*shade;
            float throatBlend=neckWeight(q);
            tone=mix(tone,throat,throatBlend);
            tone*=1.-.25*jaw*(1.-throatBlend)*smoothstep(278.,370.,-q.y);
          #endif
          #ifdef SCALP
            // The short hair beneath the locks is part of Head. Stay
            // above the temples and lift the boundary over the forehead.
            float hairline=97.+178.*smoothstep(-136.,248.,q.z);
            float above=smoothstep(hairline-10.,hairline+44.,q.y);
            float crown=smoothstep(269.,357.,q.y);
            roots=above*max(rootCoverage,crown);
            float shadow=.081+.026*max(0.,key)-.014*rootCoverage;
            vec3 undercoat=vec3(.99,.97,1.)*shadow;
            tone=mix(tone,undercoat,roots);
          #endif
        #endif
        #ifdef RIM
          float acetate=dot(tone,vec3(.299,.587,.114));
          tone=mix(tone,vec3(1.04,1.,.97)*min(acetate,.23),.84);
        #endif
        mass=_pigment.a*footprint(position,normal,eyeDir).x;
      }`,
    fragmentShader: `
      uniform sampler2D tile;
      uniform vec3 layers;
      uniform float size, density, zoomFilter;
      varying vec3 local, axis, eyeDir, normalEye, tone;
      varying float mass;
      #ifdef SCALP
        varying float roots;
      #endif
      #ifdef CURL
        varying vec4 strand;
      #endif
      float sampleGrain(vec3 p,vec3 w){
        return dot(w,vec3(texture2D(tile,p.yz,-.36).r,
          texture2D(tile,p.zx,-.36).r,texture2D(tile,p.xy,-.36).r));
      }
      void main(){
        vec3 N=normalize(normalEye), V=normalize(eyeDir);
        vec3 R=reflect(-V,N);
        float rim=pow(1.-clamp(dot(N,V),0.,1.),3.);
        vec3 rgb=max(tone,vec3(.045));
        float contrast=2.65;
        #ifdef CURL
          vec3 H=normalize(V+normalize(vec3(-.45,.8,.75)));
          float tilt=dot(strand.xyz,H);
          // Separate overlapping locks with broad, neutral crest light.
          // Strand gloss tapers at the roots, so the narrow fibres never
          // trace a bright outline around the entire silhouette.
          float sweep=pow(max(0.,1.-tilt*tilt),3.);
          float crest=smoothstep(.06,.97,dot(N,H));
          float exposed=smoothstep(.025,.72,strand.w);
          float light=(.035+.095*sweep)*crest*(.22+.78*exposed);
          rgb+=vec3(.98,.98,1.)*(light+.038*sweep*strand.w+.009*rim);
          rgb=.05+.205*(1.-exp(-max(rgb-.05,vec3(0.))/.205));
          contrast=2.15+.64*crest*exposed;
        #endif
        #ifdef AUDIO
          #ifdef PAD
            rgb*=.84;
            rgb+=.023*rim;
          #else
            rgb+=vec3(.046,.049,.052)*smoothstep(-.08,1.,R.y+.24*R.x)+.024*rim;
          #endif
          contrast=1.86;
        #endif
        #ifdef LENS
          // A sealed amber backing writes depth independently of reflection.
          float sky=smoothstep(.04,.65,R.y+.14*R.x);
          float window=exp(-pow(abs(R.y+.17*R.x-.36)*8.,2.));
          rgb=mix(vec3(.137,.092,.064),rgb,.46)+vec3(.055,.037,.015)*sky+
            vec3(.068,.062,.049)*window+vec3(.096,.046,.019)*rim;
          contrast=1.82;
        #endif
        #ifdef RIM
          rgb+=vec3(.112,.102,.089)*smoothstep(.1,.68,R.y)+.072*rim;
          contrast=1.98;
        #endif
        // Triplanar filtering in the object's coordinates avoids dragging
        // screen-space noise over the silhouette during a turn.
        vec3 weights=pow(abs(axis),vec3(4.));
        weights/=max(1.e-5,dot(weights,vec3(1.)));
        vec3 p=local*layers.x;
        float coarse=sampleGrain(p,weights);
        float middle=sampleGrain(p*1.414214,weights);
        float field=mix(coarse,middle,layers.y);
        // On small screens the original particles enlarge before reaching
        // the diameter limit. After that their spacing grows instead.
        float inspection=max(smoothstep(.015,.28,zoomFilter),
                             smoothstep(1.01,1.55,2.6*density/size));
        if(inspection>0.){
          // Crossfade into the next half-octave, leaving the coordinates
          // of all three layers fixed to the object. The last two layers
          // become the first two at the next zoom boundary.
          float fine=sampleGrain(p*2.,weights);
          #if defined(LENS) || defined(RIM)
            float shift=.87;
            float gain=.58;
          #elif defined(AUDIO) && !defined(PAD)
            float shift=.83;
            float gain=.7;
          #elif defined(BEARD) || defined(CURL) || defined(PAD)
            float shift=.37;
            float gain=.96;
          #else
            float shift=.69;
            float gain=.91;
          #endif
          float share=inspection*shift;
          field=mix(field,mix(middle,fine,layers.y),share);
          // Both blends contain the middle layer. Account for that
          // correlation so it doesn't pulse as a level passes halfway.
          vec2 pair=vec2(1.-layers.y,layers.y);
          vec3 combined=mix(vec3(pair,0.),vec3(0.,pair),share);
          contrast*=mix(1.,gain,inspection)*sqrt(dot(pair,pair)/dot(combined,combined));
        }
        float variation=(field-.15893)*layers.z*inversesqrt(max(.52,dot(weights,weights)));
        #ifdef SKIN
          // Keep the object-space grain readable where the camera sees
          // the skin between or beyond the frontal samples.
          contrast+=.64*(1.-mass);
        #endif
        #ifdef SCALP
          // Keep the recessed hair darker and finer than the outer locks.
          contrast=mix(contrast,1.85,roots);
          // Below the long curls the fitted Head carries the short haircut.
          // Its darkest values fall below the paper tone and lose all
          // texture. Follow the back of the skull in surface coordinates.
          vec3 q=local*220.;
          float back=smoothstep(128.,277.,-q.z);
          float hem=-253.+.0016*q.x*q.x;
          float fade=smoothstep(hem-74.,hem+52.,q.y);
          float dark=1.-smoothstep(.088,.186,max(rgb.r,rgb.g));
          float crop=back*fade*dark*(1.-smoothstep(74.,236.,q.y));
          // Draw short overlapping strokes from the elongated channel of
          // the existing mipmapped grain. Vary their lay in small tufts.
          float around=1.8*atan(q.x,max(1.,-q.z));
          vec2 lay=vec2(around,local.y);
          lay.x+=.026*sin(11.*lay.x+7.*lay.y)+.009*cos(29.*lay.y-17.*lay.x);
          lay.y+=.017*sin(18.*around+4.*lay.y);
          float down=texture2D(tile,lay*vec2(1.06,.39)).a;
          float tuft=texture2D(tile,lay*vec2(.23,.14)+.41).a;
          float bounce=.082+.021*max(0.,dot(N,normalize(vec3(-.5,.3,1.))));
          vec3 shortHair=vec3(1.04,1.,.97)*(bounce+.089*tuft+.127*down);
          rgb=mix(rgb,max(rgb,shortHair),crop);
          contrast=mix(contrast,2.26,crop);
        #endif
        float remaining=(1.-mass)/max(.6,1.-.37*mass);
        vec3 body=mix(vec3(.063),rgb,remaining);
        vec3 grain=rgb*variation*contrast*sqrt(remaining);
        gl_FragColor=vec4(max(vec3(.057),body+grain),1.);
      }`,
  });
};
