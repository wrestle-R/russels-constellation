import type { DiagnosticPass } from "./particles";
import { restoreContactColor } from "./contact";
import { coverageShader, pigmentShader, pointShare, skinResponse } from "./particles";
import * as THREE from "three";

const side = 64;
const tileWidth = 0.044; // metres in the head's coordinate system
export const grainSpacing = tileWidth / side;

// Build a tile of evenly spaced grains. Relax the points on a torus so
// there is no seam or regular grid when the pattern repeats.
export function grainTile() {
  let seed = 78165;
  function random() {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return seed / 4294967296;
  }
  const size = 1024;
  const dots = Array.from({ length: side * side }, (_, i) => {
    const y = Math.floor(i / side);
    return new THREE.Vector2((i % side) + random(), y + random());
  });
  const bins = Array.from({ length: dots.length }, () => [] as THREE.Vector2[]);
  const bin = (x: number, y: number) =>
    bins[(x & (side - 1)) + side * (y & (side - 1))];
  for (let step = 0; step < 17; step++) {
    for (const b of bins) b.length = 0;
    for (const p of dots) bin(p.x, p.y).push(p);
    for (const p of dots) {
      const x = Math.floor(p.x),
        y = Math.floor(p.y);
      for (let i = x - 1; i <= x + 1; i++)
        for (let j = y - 1; j <= y + 1; j++) {
          for (const q of bin(i, j)) {
            const dx = p.x - q.x - side * Math.round((p.x - q.x) / side);
            const dy = p.y - q.y - side * Math.round((p.y - q.y) / side);
            const d = Math.sqrt(dx * dx + dy * dy);
            if (d > 0 && d < 0.867) {
              const push = 0.36 * (0.867 / d - 1);
              p.x += dx * push;
              p.y += dy * push;
            }
          }
        }
      p.x = THREE.MathUtils.euclideanModulo(p.x, side);
      p.y = THREE.MathUtils.euclideanModulo(p.y, side);
    }
  }
  const bytes = new Uint8Array(size * size * 4);
  function store(index: number, value: number) {
    bytes[index] = Math.min(255, bytes[index] + Math.round(value));
  }
  const sigma = 17.0 / 256;
  for (const p of dots) {
    const x = p.x * 16,
      y = p.y * 16;
    const sizeScale = 0.9 + 0.2 * random();
    const intensity = 0.72 + 0.28 * random();
    // The alpha channel holds a second, elongated impression. Vary the
    // direction periodically so neighbouring strokes flow across tile edges.
    const angle = 1.3 * Math.sin(x * Math.PI / 128) + Math.cos(y * Math.PI / 64);
    const along = Math.cos(angle), across = Math.sin(angle);
    for (let j = -11; j <= 11; j++)
      for (let i = -11; i <= 11; i++) {
        const u = Math.floor(x) + i,
          v = Math.floor(y) + j;
        const d2 = (u + 0.5 - x) ** 2 + (v + 0.5 - y) ** 2;
        const index = ((u & 1023) + (v & 1023) * size) * 4;
        const mass = 255 * intensity * Math.exp((-d2 * sigma) / sizeScale);
        // Preserve the signed displacement to the centre of each grain in
        // the green and blue channels. Weight it by opacity for mipmaps.
        const dx = u + 0.5 - x, dy = v + 0.5 - y;
        const a = (along * dx + across * dy) / 1.85;
        const b = (along * dy - across * dx) * 1.85;
        store(index + 3, 255 * intensity * Math.exp((-(a * a + b * b) * sigma) / sizeScale));
        store(index, mass);
        store(index + 1, mass * (0.5 + (u + 0.5 - x) * 0.056));
        store(index + 2, mass * (0.5 + (v + 0.5 - y) * 0.056));
      }
  }
  const texture = new THREE.DataTexture(bytes, size, size, THREE.RGBAFormat);
  texture.generateMipmaps = true;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.magFilter = THREE.LinearFilter;
  texture.needsUpdate = true;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  return texture;
}

// Sample the same microscopic texture in object space on all three
// planes. Mip filtering integrates subpixel grains as the head turns.
export function stipple(
  mesh: THREE.Mesh,
  tile: THREE.Texture,
  layers: THREE.IUniform<THREE.Vector3>,
  size: THREE.IUniform<number>,
  density: THREE.IUniform<number>,
  zoomFilter: THREE.IUniform<number>,
  pass: DiagnosticPass = null,
) {
  const curl = mesh.name === "Curls",
    lens = mesh.name === "Amber_lenses";
  const audio = mesh.userData.part === "headphones";
  const glasses = mesh.userData.part === "glasses";
  if (mesh.name === "Head" && !pass) restoreContactColor(mesh.geometry);
  return new THREE.ShaderMaterial({
    vertexColors: true,
    defines: {
      ...(lens ? { AMBER_LENS: 1 } : {}),
      ...(mesh.name === "Eyes" ? { EYES: 1 } : {}),
      ...(mesh.name === "Eyelids" ? { EYELIDS: 1 } : {}),
      ...(mesh.name === "Bridge" ? { BRIDGE: 1 } : {}),
      ...(mesh.name === "Head" ? { SCALP: 1 } : {}),
      ...(mesh.name === "Headphone_shells" ? { SHELL: 1 } : {}),
      ...(mesh.name === "Headband" || mesh.name === "Yokes" ? { BAND: 1 } : {}),
      ...(mesh.name === "Stubble" ? { BEARD: 1 } : {}),
      ...(mesh.geometry.hasAttribute("_flow") ? { STRAND_LIGHTING: 1 } : {}),
      ...(mesh.geometry.hasAttribute("_fill") ? { STUDIO_FILL: 1 } : {}),
      ...(mesh.geometry.hasAttribute("_pigment") ? { SURFACE_SAMPLES: 1 } : {}),
    },
    uniforms: {
      tile: { value: tile },
      layers,
      size,
      density,
      zoomFilter,
      audio: { value: Number(audio) },
      frame: { value: Number(glasses && !lens) },
      skin: { value: mesh.name === "Head" ? 1 : 0 },
      curls: { value: Number(curl) },
      gain: {
        value: audio ? 0.696 : glasses && !lens ? 0.69 : 0.731,
      },
      sheen: {
        value: curl
          ? 0.15
          : lens
            ? 0.036
            : audio
              ? 0.205
              : glasses
                ? 0.27
                : 0.021,
      },
      grain: {
        value: curl
          ? 0.85
          : lens
            ? 1.08
            : glasses
              ? 0.805
              : audio
                ? 0.87
                : 0.81,
      },
      lens: { value: lens ? 1 : 0 },
    },
    vertexShader: `
      #ifdef STRAND_LIGHTING
        attribute vec4 _flow;
      #endif
      #ifdef SURFACE_SAMPLES
        attribute vec4 _pigment;
        ${coverageShader}
      #endif
      // Shader landmarks are in the sculpt's coordinates, before
      // aligning the chin, lips and bridge with the original cutout.
      vec3 landmarks(vec3 p) {
        #ifdef SURFACE_SAMPLES
          p.y+=mix(12.,57.,smoothstep(42.,374.,p.z));
          p.x-=7.*smoothstep(203.,352.,p.z);
          p.z-=.060*p.y;
        #endif
        return p;
      }
      varying float cover, sampleBlend;
      varying vec3 pos, weights, ink;
      varying vec2 plane;
      #ifdef AMBER_LENS
        varying float frontalLight;
      #endif
      #if defined(SCALP) && defined(SURFACE_SAMPLES)
        varying vec3 sourceLight;
      #endif
      #ifdef STUDIO_FILL
        attribute vec4 _fill, _bounce;
      #endif
      uniform float sheen, lens, gain, skin, curls, frame, audio;
      #ifndef SURFACE_SAMPLES
        uniform float size, density;
      #endif
      ${pigmentShader}
      void main(){
        vec4 eye=modelViewMatrix*vec4(position,1.);
        vec3 N=normalize(normalMatrix*normal);
        // Glass reflects along a continuous curve. The fitted mesh normals
        // include small dents which would split the strip light into dark
        // islands as the head pitches upward.
        if (lens>0.) {
          vec3 glassNormal=vec3(position.x*12.7,(position.y-.006)*3.2-.064,1.);
          N=normalize(normalMatrix*glassNormal);
        }
        vec3 V=normalize(-eye.xyz);
        #ifdef AMBER_LENS
          frontalLight=smoothstep(.68,.99,normalMatrix[2].z);
        #endif
        vec3 L=normalize(vec3(-.5,.85,.65));
        float diffuse=max(0.,dot(N,L));
        float rim=pow(1.-max(0.,dot(N,V)),3.);
        float spec=pow(max(0.,dot(N,normalize(L+V))),46.);
        float edge=pow(max(0.,dot(N,normalize(vec3(.78,.6,.3)))),28.);
        vec3 base=pow(color.rgb,vec3(.4545));
        float warmth=smoothstep(.03,.25,base.r-base.b);
        base=mix(base,vec3(dot(base,vec3(.3,.59,.11))),warmth*.035);
        base*=mix(vec3(1.),vec3(1.,1.,.99),warmth);
        vec3 reflection=mix(vec3(1.),vec3(1.,.81,.654),skin);
        ink=base*gain*(.775+.188*diffuse+.064*rim)
            +reflection*(sheen*(spec+.64*edge)+.012*rim);
        // The acetate and amber glass share the same softbox. The glass
        // reflects a thin line along its upper edge and transmits warm light.
        vec3 R=reflect(-V,N);
        float strip=exp(-pow(abs(R.y-.32+.16*R.x)/.048,2.));
        float skyline=smoothstep(.18,.32,R.y+.16*R.x);
        float upperFrame=smoothstep(-.014,.002,position.y);
        ink+=frame*(.11*strip+.088*skyline+.07*rim)*(.32+.68*upperFrame);
        ink+=lens*vec3(.062,.046,.031)*(.58*skyline+.55*strip);
        // Grazing light reveals the bevel at the edge of the cups.
        float bevel=pow(1.-max(0.,dot(N,V)),5.);
        ink+=audio*(.032*bevel+.030*strip+.012*skyline)*smoothstep(-.25,.7,N.y);
        ink*=1.-lens*.08;
        float upper=smoothstep(.001,.017,position.y);
        ink+=lens*upper*vec3(.036,.031,.012)*(.2+.8*skyline);
        float amber=smoothstep(.006,.04,-position.x)*smoothstep(-.014,.005,-position.y);
        ink+=lens*vec3(.048,.014,.001)*amber;
        ink+=lens*vec3(.058,.022,.005)*pow(1.-max(0.,dot(N,V)),2.);
        // A warm key and cooler edge light shape the cheeks and temples.
        ink*=mix(vec3(1.),vec3(1.,.998,.981),warmth);
        if (skin>0.) {
          vec3 p=landmarks(position/.0002);
          float y=640.-p.y;
          float cheek=smoothstep(24.,170.,abs(p.x))*smoothstep(520.,700.,y)*(1.-smoothstep(845.,975.,y));
          float nose=(1.-smoothstep(58.,106.,abs(p.x)))*smoothstep(340.,410.,p.z);
          ink*=1.+.04*cheek+.018*nose;
          float wing=exp(-pow(abs(abs(p.x)-73.)/30.,2.)-pow(abs(y-774.)/16.,2.));
          ink*=1.-.17*wing*smoothstep(320.,374.,p.z);
          // Occlusion in the recessed opening and soft light on the alar rim.
          vec2 aperture=vec2(abs(p.x)-42.,p.z-441.+.47*(abs(p.x)-42.));
          float radius=length(aperture/vec2(22.,21.));
          float underside=smoothstep(743.,754.,y)*(1.-smoothstep(775.,795.,y));
          ink*=1.+underside*(.16*exp(-pow(abs(radius-1.18)/.25,2.))
            -.62*(1.-smoothstep(.61,1.11,radius)));
          ink*=1.-.17*(1.-smoothstep(252.,336.,y));
          float forehead=exp(-pow(abs(y-466.)/75.,2.))*smoothstep(183.,331.,p.z);
          ink*=1.-.085*forehead;
          float face=smoothstep(90.,318.,p.z)*smoothstep(310.,408.,y)*(1.-smoothstep(944.,1068.,y));
          ink*=1.+vec3(.021,.092,.072)*face;
          // Gentle fill around the muzzle. The jaw remains in shadow.
          float muzzle=(1.-smoothstep(72.,160.,abs(p.x)))*smoothstep(240.,340.,p.z);
          float lipY=y+24.*pow(abs(p.x)/140.,2.);
          ink*=1.+.14*muzzle*exp(-pow(abs(lipY-890.)/41.,2.));

          ink+=muzzle*vec3(.038,.026,.024)*exp(-pow(abs(lipY-889.)/9.,2.));
          // The chin shades the neck as it tilts towards the key light.
          float down=smoothstep(.16,.74,(normalMatrix*vec3(0.,1.,0.)).z);
          float neck=smoothstep(965.,1138.,y)*(1.-smoothstep(158.,236.,p.z));
          ink*=1.+(.12-.77*down)*neck;
          float chin=smoothstep(905.,1085.,y)*smoothstep(120.,305.,p.z);
          ink*=1.-.30*chin*(1.-smoothstep(-.84,.05,normal.y));
          // Contact shadows under the glasses and ear cushions.
          float x=abs(p.x);
          float temple=smoothstep(202.,291.,x)*smoothstep(-100.,92.,p.z);
          float orbit=smoothstep(110.,250.,p.z)*smoothstep(23.,108.,x);
          float glasses=.29*temple*exp(-pow(abs(y-615.)/26.,2.))
            +.115*orbit*exp(-pow(abs(y-729.)/62.,2.));
          float cushion=length(vec2((p.z+138.)/183.,(y-683.)/207.));
          float headphones=.4*smoothstep(157.,238.,x)*(1.-smoothstep(.95,1.32,cushion));
          ink*=1.-glasses-headphones;
        }
        ink+=lens*vec3(.038,.02,.005)*pow(max(0.,dot(R,normalize(vec3(-.62,.22,.77)))),16.);
        // Fade the specular highlights where curls enter the nape.
        ink*=1.-.28*curls*smoothstep(.014,.059,-position.z)*(1.-smoothstep(.03,.112,position.y));
        float glint=pow(max(0.,dot(N,normalize(vec3(-.28,.86,.43)))),55.);
        float litHair=smoothstep(-.05,.1,position.y)*(1.-smoothstep(.2,.94,N.z)*.37);
        ink+=curls*(.122*glint+.034*rim)*litHair;
        ink*=mix(vec3(1.),vec3(.976,1.004,1.038),curls);
        ink*=1.-.19*curls*smoothstep(.40,.73,max(ink.r,ink.b));
        ink+=curls*(.048*strip+.018*skyline+.064*glint)*litHair;
        // Preserve deep shadows between the strands while revealing their edges.
        ink+=curls*.09*smoothstep(.21,.48,ink.r)*litHair;
        #ifdef STUDIO_FILL
          // Direction of the studio fill in local coordinates. The two
          // attributes store a smooth lighting response for each vertex.
          vec3 d=vec3(normalMatrix[0].z,normalMatrix[1].z,normalMatrix[2].z);
          vec4 order1=vec4(d,1.73205*d.x*d.y);
          vec4 order2=vec4(1.73205*d.y*d.z,1.73205*d.z*d.x,
            .866025*(d.x*d.x-d.y*d.y),1.5*d.z*d.z-.5);
          float fill=(dot(order1,_fill)+dot(order2,_bounce))*(127./(3.*255.));
          ink=max(ink+vec3(fill*(1.-.22*lens)),vec3(.012));
        #endif
        // Separate the lit fibres from the dark body of each lock.
        ink+=curls*litHair*.087*smoothstep(.22,.47,ink.r);
        ink*=1.-.14*curls*(1.-smoothstep(.11,.23,ink.r));
        if (skin>0.) {
          vec3 p=landmarks(position/.0002);
          // Blend the newly rounded cut into the side of the neck.
          // The studies have different cropping here, so their shadows
          // cannot describe the surface underneath the bust.
          float drop=-p.y-.30*(p.z+119.);
          float lower=smoothstep(385.,525.,drop)*(1.-smoothstep(124.,205.,p.z));
          float shade=1.-.09*smoothstep(515.,597.,drop);
          float tilt=smoothstep(.16,.74,(normalMatrix*vec3(0.,1.,0.)).z);
          vec3 throat=vec3(.467,.329,.212)*shade*(1.-.52*tilt);
          // Continue the chin shadow across the side of the neck when
          // looking down past the ear cups.
          float side=smoothstep(217.,425.,drop)*(1.-smoothstep(-48.,160.,p.z));
          ink=mix(ink,throat,.57*max(lower,side*tilt));
          // A broad reflection softens the transition under the inner rim.
          float socket=exp(-pow(abs(abs(p.x)-97.)/64.,2.)-pow(abs(p.y+64.)/28.,2.));
          ink+=vec3(.051,.031,.017)*socket*smoothstep(229.,320.,p.z);
          float lip=640.-p.y+22.*pow(abs(p.x)/140.,2.);
          float smile=smoothstep(255.,330.,p.z)*(1.-smoothstep(115.,152.,abs(p.x)));
          ink+=smile*vec3(.026,.019,.015)*exp(-pow(abs(lip-888.)/7.8,2.));
        }
        ink+=lens*vec3(.054,.024,.004)*amber;
        // Cool the brightest points on the bridge of the nose and forehead.
        ink+=skin*vec3(-.012,.006,.017)*smoothstep(.32,.53,ink.r);
        ink*=1.-frame*(1.-upperFrame)*.08;
        // Reflected light at the back of the curls separates the nape from the field.
        float hair=smoothstep(.025,.063,-position.z)*(1.-smoothstep(.051,.104,position.y));
        float edgeLight=max(0.,1.-abs(dot(N,V)));
        float darkHair=1.-smoothstep(.095,.22,ink.r);
        ink+=(curls+skin)*hair*darkHair*vec3(1.,.91,.83)*(.032+.094*edgeLight);
        ink+=lens*vec3(.024,.017,.012)*(1.-smoothstep(.13,.28,ink.r));
        pos=position/${tileWidth};
        plane=(modelViewMatrix*vec4(pos,0.)).xy;
        weights=abs(normal);
        cover=0.;
        sampleBlend=0.;
        #ifdef SURFACE_SAMPLES
          sampleBlend=sampleWeight(position,V);
          vec2 factor=contribution(normal,normalMatrix*normal,V,position);
          float opticalWindow=lens*eyeWindow(position/.0002);
          cover=_pigment.a*factor.x*(1.-.94*opticalWindow);
          #ifdef SCALP
            // The fitted photo already contains the broad light falling
            // across the face. Preserve that variation between the dots.
            float sourceY=dot(_pigment.rgb,vec3(.299,.587,.114));
            float lit=smoothstep(.18,.73,sourceY);
            vec3 sourceTint=_pigment.rgb/max(.18,sourceY);
            sourceLight=_pigment.a*lit*mix(sourceTint,vec3(1.),.22+.45*lit);
          #endif
          vec3 albedo=min(vec3(1.08,1.015,.99),pow(_pigment.rgb,vec3(.92))*1.30)*vec3(.39,.36,.33)+vec3(.021);
          vec3 lamp=normalize(vec3(-.5,.85,.65));
          float dome=max(0.,dot(N,lamp))-max(0.,dot(normal,lamp));
          float bounce=0.;
          #ifdef STUDIO_FILL
            bounce=fill-(_fill.z+_bounce.w)*(127./(3.*255.));
          #endif
          albedo=albedo*(1.+.16*dome)+clamp(.45*bounce,-.055,.055);
          float receiving=smoothstep(.015,.42,normal.z);
          float detail=smoothstep(.036,.06,-position.y)*(1.-smoothstep(.019,.041,abs(position.x)));
          // Let the smooth lighting take over from projected albedo noise
          // across the brow and cheek as the camera moves closer.
          float inspect=smoothstep(1.05,2.45,density*2.6/size);
          float sourceWeight=(.09+skin*(.19*(1.-.54*inspect)+.55*detail)+lens*.49+frame*.08)*mix(.42,1.,receiving)*_pigment.a;
          ink=mix(ink,albedo,sourceWeight*(1.-.62*opticalWindow));
          cover=cover*.55/(1.-cover*.45);
          float overlap=clamp(size/(density*2.6)-1.,0.,1.1);
          cover+=.22*overlap*cover*(1.-cover);
          // Only displace the fraction of surface grain carried by the
          // point layer. Keep the calibrated lens coating independent.
          if(lens==0. && frame==0.) cover*=${pointShare};
          #if defined(SCALP) || defined(BEARD)
            // At the minimum sprite diameter several samples share a
            // footprint. Each replaces only its own cell's area of grain.
            float cell=min(1.,density*2.6/size);
            cover*=cell*cell;
          #endif
        #endif
        // Fine relief belongs to the surface. Keep the crease and the
        // nostril openings defined even where the 2D rays are oblique.
        if (skin>0.) {
          // Cool, dark scalp below the warm, reflective curl bundles.
          float roots=smoothstep(.042,.072,position.y);
          roots=max(roots,smoothstep(.012,.069,-position.z)*smoothstep(-.024,.023,position.y));
          ink=mix(ink,ink*vec3(.81,.77,.73),roots);
          vec3 q=position/.0002;
          float x=q.x-8.;
          float lip=q.y+288.2-23.*pow(abs(x/144.),2.);
          float lips=smoothstep(296.,355.,q.z)*(1.-smoothstep(112.,161.,abs(x)));
          ink*=1.-lips*.75*exp(-pow(abs(lip)/5.2,2.));
          ink+=lips*vec3(1.,.58,.55)*.062*exp(-pow(abs(lip+13.)/9.,2.));
          float bridgeLight=exp(-pow(abs(x)/18.,2.)-pow(abs(q.y+71.)/66.,2.));
          ink+=vec3(.063,.046,.027)*bridgeLight*smoothstep(350.,421.,q.z);
          float wing=abs(q.x-5.)-46.;
          float radius=length(vec2(wing/21.,(q.z-439.+.68*wing-.042*q.x)/19.));
          float underside=smoothstep(138.,154.,-q.y)*(1.-smoothstep(188.,204.,-q.y));
          ink*=1.+underside*(.18*exp(-pow(abs(radius-1.22)/.21,2.))-.72*(1.-smoothstep(.73,1.29,radius)));

          float brow=abs(q.x-5.);
          float depth=smoothstep(306.,378.,q.z);
          float band=q.y+216.+.0036*pow(brow,2.);
          float moustache=exp(-pow(abs(band)/24.,2.))*depth*
              (1.-smoothstep(103.,148.,brow))*smoothstep(1.,17.,brow);
          float chin=exp(-pow(abs(q.y+406.)/68.,2.))*
              depth*(1.-smoothstep(44.,142.,brow));
          float furrow=exp(-pow(abs(lip+51.)/11.,2.))*lips;
          float lower=exp(-pow(abs(lip+17.)/9.,2.))*lips;
          float under=exp(-pow(abs(lip)/4.9,2.))*lips;
          float philtrum=exp(-pow(abs(brow-22.)/12.,2.))*lips*exp(-pow(abs(lip-32.)/11.,2.));
          float upper=exp(-pow(abs(lip-15.)/13.,2.))*lips;
          float smileEdge=exp(-pow(abs(brow-131.)/12.,2.)-pow(abs(lip+4.)/19.,2.))*depth;
          float darkWing=exp(-pow(abs(wing-5.)/23.,2.)-pow(abs(q.y+175.-.18*wing)/11.,2.))*smoothstep(389.,436.,q.z);
          ink*=1.-0.81*(.41*moustache+.31*under+.27*furrow+.41*smileEdge+.64*darkWing);
          ink+=0.81*(vec3(.059,.041,.034)*upper+vec3(.177,.092,.083)*lower+vec3(.039,.028,.019)*chin+.017*philtrum);
          // Preserve the red-to-green ratio in the light above the glasses.
          float browLight=smoothstep(.019,.054,position.z)*smoothstep(.002,.026,position.y)*(1.-roots);
          ink*=mix(vec3(1.),vec3(1.011,.939,.964),browLight*smoothstep(.23,.45,ink.r));
          // Keep the forehead reflection warm under the cool rim light.
          ink+=vec3(.016,-.019,-.023)*smoothstep(.018,.052,position.z)*smoothstep(.002,.025,position.y);
        }
        // Warm strip reflected by the amber lens and edges of the acetate.
        if (lens>0.) {
          float gleam=exp(-pow(abs(R.y-.18+.30*R.x)/.082,2.));
          float light=smoothstep(-.002,.015,-position.y);
          ink+=vec3(.016,.009,.003)*(light+.55*gleam);
          ink*=vec3(1.008,.985,.961);
          // The rear coating reflects less light back towards the eye.
          ink*=mix(vec3(.68,.71,.77),vec3(1.),smoothstep(-.2,.04,dot(N,V)));
          ink+=vec3(.025,.013,.0)*skyline;
        }
        ink+=frame*(.029+.104*strip+.058*rim)*(.38+.62*upperFrame);

        // Soft, dark fabric panels keep the bevel visible in profile.
        ink*=mix(vec3(1.),vec3(.982,.943,.901),audio);
        ink*=1.-skin*(.005+.015*smoothstep(.012,.06,position.z));
        ink+=lens*vec3(.023,.013,.006)*smoothstep(.0,.015,-position.y);

        // Glints travel along the edges of the ear cups and headband.
        #ifdef BAND
          float crownLight=smoothstep(.046,.103,position.y)*smoothstep(.08,.71,normalMatrix[1].z);
          ink+=vec3(.076,.068,.060)*(.39+.53*abs(normal.z)+.32*crownLight);
        #endif
        #ifdef SHELL
          float lip=exp(-pow(abs(abs(normal.x)-.61)/.19,2.));
          ink+=vec3(.076,.07,.064)*lip*smoothstep(.063,.086,abs(position.x));
        #endif
        float flange=pow(clamp(1.-abs(dot(N,V)),0.,1.),2.);
        ink+=frame*vec3(.070,.059,.049)*(.59*flange+.7*abs(normal.y));
        #ifdef BRIDGE
          // A continuous highlight over the top of the saddle, with the
          // same finish as the rim on either side.
          float arc=smoothstep(.44,.96,normal.y);
          ink=mix(ink,vec3(.22,.18,.158)+arc*vec3(.21,.202,.192),.48);
        #endif
        // Preserve a warm amber transmission below the shaded top of the lenses.
        float pool=smoothstep(.002,.022,-position.y);
        ink*=mix(vec3(1.),vec3(.92,.83,.71),lens);
        ink+=lens*vec3(.052,.018,.001)*pool;
        ink+=lens*strip*vec3(.046,.035,.023);
        ink*=mix(vec3(1.),vec3(.973,1.036,1.04),lens);
        ink*=mix(vec3(1.),vec3(1.035,.993,.925),skin);
        ink+=skin*smoothstep(.05,.083,-position.z)*smoothstep(-.06,-.035,position.y)*
          vec3(.044,.035,.029)*(.45+.55*smoothstep(.05,.175,ink.r));
        ink+=frame*vec3(.043,.021,.008)*upperFrame;
        // A grazing reflection travels across the clear coat.
        ink+=frame*vec3(.026,.021,.016)*pow(max(0.,dot(R,normalize(vec3(.77,.61,.15)))),11.);
        ink+=audio*vec3(.031,.027,.022)*smoothstep(.39,.62,base.r)*(.23+.77*abs(N.y));
        ink*=1.-audio*.06*(1.-smoothstep(.17,.35,ink.r))-.078*frame*(1.-smoothstep(.22,.47,ink.r));
        ink+=frame*vec3(.123,.102,.081)*(1.-upperFrame)*(.4+.6*rim);
        #ifdef BEARD
          // Short hairs catch a narrow warm reflection across the cheek.
          ink+=vec3(.069,.05,.036)*smoothstep(.30,.63,base.r);
        #endif
        #ifdef STRAND_LIGHTING
          // A lock shares a broad highlight with finer reflections on
          // the individual fibres as they leave its curve.
          vec3 T=normalize(normalMatrix*_flow.xyz);
          float width=_flow.w;
          vec3 local=position*vec3(8.4,7.9,7.8)+vec3(0.,-.17,.104);
          vec3 outward=normalize(normalMatrix*local);
          vec3 H=normalize(vec3(-.46,.89,.41)+V);
          vec3 K=normalize(vec3(1.,.71,-.13)+V);
          float key=smoothstep(-.21,.79,dot(outward,H));
          float streak=exp(-pow(abs(dot(H,T)+.04)/.255,2.));
          float shine=exp(-pow(abs(dot(K,T)-.08)/.156,2.));
          float grazing=smoothstep(-.64,.61,dot(N,H));
          float fiber=(key*streak*(.31+.69*grazing)+.52*shine*smoothstep(-.28,.82,dot(outward,K)))*width;
          ink*=mix(0.88,0.92,smoothstep(.1,.42,ink.r));
          ink*=.82+.32*smoothstep(.064,.22,ink.r);
          ink+=vec3(1.,0.793,0.665)*(0.325*fiber);
          ink+=vec3(1.,.9,.84)*width*0.25*smoothstep(.4,.94,dot(N,K))*shine;
          ink+=vec3(.039,.032,.027)*width*key;
          float nape=smoothstep(.034,.075,-position.z)*(1.-smoothstep(.025,.085,position.y));
          ink+=vec3(.12,.10,.084)*nape*(.31+1.22*width)*(.20+.80*grazing);
          // Light the stray strands around the body of each curl.
          float fringe=smoothstep(.56,.815,width);
          float filament=fringe*(.18+.82*max(key,shine));
          ink*=.675+.284*fringe;
          ink+=vec3(1.,.872,.753)*filament*(.162+.244*streak)*(1.-.59*nape);
          ink*=.935;
          ink+=vec3(.186,.158,.134)*smoothstep(.25,.55,base.r);
          ink+=vec3(.027,.022,.018)*(.60+.40*key)*(1.-fringe)*(1.-smoothstep(.125,.36,ink.r));
          // A narrow reflection along the fibres inside each crest. The
          // broad key light colours the lock, only a few fibres catch this.
          float taper=smoothstep(.24,.52,width)*(1.-smoothstep(.81,1.,width));
          float satin=exp(-pow(abs(dot(T,H)+.056)/.120,2.));
          float edgeKey=smoothstep(.06,.44,dot(outward,K));
          float cascade=exp(-pow(abs(dot(T,K)-.043)/.105,2.));
          float lobe=satin*key*smoothstep(.08,.79,dot(N,H))
            +.85*edgeKey*cascade*smoothstep(.1,.79,dot(N,K));
          ink+=vec3(1.,.917,.826)*.235*taper*lobe*(1.-nape);
          // Softer, shared body of the lock beneath the narrow glints.
          float body=1.-smoothstep(.16,.43,ink.r);
          ink*=.871+.062*(1.-body);
          float rear=smoothstep(.012,.048,-position.z);
          // Diffuse bounce underneath the back curls leaves their
          // silhouettes legible without another silver rim.
          ink+=rear*body*vec3(.054,.046,.039)*(.43+.57*grazing);
          ink+=mix(vec3(.019,.017,.016),vec3(.034,.028,.023),rear)*body*(.4+.6*key);
          ink+=mix(vec3(.102,.075,.058),vec3(.10,.095,.098),rear)*(.35+.65*key)*grazing*streak*width;

          // Split broad crests into a dim body and narrow travelling glints.
          ink*=.74*vec3(1.,.954,.884);
          ink*=1.-.12*smoothstep(.042,.077,position.z)*smoothstep(.12,.37,ink.r);
          // Deepen the valleys between locks without dimming fine strands.
          float relief=smoothstep(.015,.073,position.y)*(1.-.55*fringe);
          ink=max(vec3(.015),ink*(1.25+.49*relief)-(.041+.076*relief));
          ink+=fringe*vec3(.067,.064,.061)*(.3+.7*streak);
          ink+=vec3(.071,.058,.046)*streak*width*shine;
          ink+=.047*fringe*streak*key*vec3(1.,.77,.54);
          float frontLight=smoothstep(.78,.99,normalMatrix[2].z);
          ink+=vec3(.056,.063,.07)*frontLight*fringe*streak*key;
          float threadLight=max(frontLight,smoothstep(.34,.68,-normalMatrix[1].z));
          float topLight=smoothstep(.02,.29,normalMatrix[1].z);
          ink=max(vec3(.015),ink+threadLight*(ink-.18)*.22);
          ink*=1.-topLight*(.065+.10*smoothstep(.18,.57,ink.r));
          ink=max(vec3(.015),ink+.10*relief*(ink-.21));
          // Reduce the continuous bands of light on the widest curl tubes.
          ink*=1.-.09*relief*smoothstep(.17,.41,ink.r);
          // Let the broad lock carry the light. Only fibres aligned with
          // the key should break the dark gaps between neighbouring locks.
          float silk=streak*key*smoothstep(.32,.73,width);
          ink*=1.+relief*(.31*silk-.16*(1.-smoothstep(.14,.32,ink.r)));
          ink*=1.-.095*(1.-frontLight)*smoothstep(.28,.62,ink.r);
        #endif
        #ifdef SCALP
          // Carry the skin tone continuously into the underside. The plane of
          // the cut slopes up towards the nape, so height alone leaves a seam.
          vec3 p=position/.0002;
          float depth=-p.y-.34*(p.z+153.);
          float baseBlend=smoothstep(376.,567.,depth)*(1.-smoothstep(97.,198.,p.z));
          float incline=-normalMatrix[1].z;
          float shade=1.-.08*smoothstep(421.,656.,depth);
          float neckBounce=1.-.66*smoothstep(.02,.79,-incline);
          float neckEdge=1.+.21*dot(N,L)*(1.-smoothstep(490.,634.,depth));
          float reflected=smoothstep(90.,229.,abs(p.x-6.));
          vec3 throat=(vec3(.564,.35,.192)+reflected*vec3(.054,.032,.021))*shade*neckBounce*neckEdge;
          float frontNeck=smoothstep(-.45,.82,normalMatrix[2].z);
          throat*=1.06-.17*frontNeck;
          throat*=1.-.21*frontNeck*smoothstep(-.32,.04,normalMatrix[1].z);
          // Keep the sculpted hollows visible beneath the reflected fill.
          ink=mix(ink,throat,0.43*baseBlend);
          // The cap turns under the nape on an oblique axis. Let the
          // grazing light die away as the surface rounds underneath.
          float facing=dot(normal,normalize(vec3(0.,-1.,-.34)));
          float below=dot(vec2(normalMatrix[1].z,normalMatrix[2].z),normalize(vec2(-1.,-.34)));
          float roll=smoothstep(-.37,.98,facing);
          float cut=smoothstep(411.,674.,depth-0.54*(p.z+141.));
          float floorFill=smoothstep(.57,.98,below);
          float cap=smoothstep(358.,571.,depth);
          float falloff=.045+.48*floorFill;
          ink*=1.-cap*falloff*(.70*cut+.19*roll+.11);
          // Diffuse bounce from below keeps the rounded end visible. Fade
          // by the local normal so the perimeter shares the same shadow.
          float underside=cap*floorFill;
          vec2 radius=vec2((p.x-6.)/270.,(p.z+139.)/220.);
          float hollow=1.-smoothstep(.04,.94,dot(radius,radius));
          float reflectedLight=.36-.17*hollow+.062*(1.-roll)+.087*dot(N,L);
          ink=mix(ink,reflectedLight*vec3(1.,.723,.56),underside*(.62+.26*roll));
          // Contact shadow in the hollow under the jaw.
          float throatLine=exp(-pow(abs(p.y+451.+.0022*(p.x-7.)*(p.x-7.))/80.,2.));
          float shadow=throatLine*smoothstep(-95.,113.,p.z)*(1.-smoothstep(255.,338.,p.z));
          ink*=1.-.074*shadow;
          float neckFill=baseBlend*frontNeck*smoothstep(-.28,.14,normalMatrix[1].z);
          ink*=1.-.15*neckFill;
          float sideFill=smoothstep(.15,.51,abs(normalMatrix[0].z));
          ink*=1.+neckFill*(.23*sideFill-.25*smoothstep(.04,.27,normalMatrix[1].z));
          float shallow=frontNeck*(1.-sideFill)*smoothstep(-.25,.03,normalMatrix[1].z);
          ink*=1.-baseBlend*shallow*vec3(.095,.13,.17);
        #endif
        #ifdef EYES
          // Preserve the pupil and iris for side views beyond the rim.
          // Use the cornea's own painted reflection. A second reflection
          // from the frontal photograph would move independently of it.
          cover=0.;
          // The lower lid shades the exposed sclera when viewed from below.
          float lidShade=smoothstep(.04,.36,-normalMatrix[1].z);
          float catchlight=smoothstep(.55,.85,base.g);
          ink=max(vec3(.02),base*1.06-.012)*(1.-.42*lidShade);
          // Keep the corneal reflection independent of the socket shadow.
          float socketFill=1.-smoothstep(-.024,.024,position.x);
          ink*=1.+(.22*socketFill-.10)*(1.-catchlight);
          // The lid and tinted lens shade the corneal glint from below.
          ink*=1.-.36*lidShade*catchlight;
          ink+=vec3(.11,.106,.088)*catchlight*(1.-lidShade);
        #endif
        #ifdef EYELIDS
          // An opaque lid sits behind the glass. Projected lens samples
          // otherwise cut a second line of dark holes across the crease.
          float lowerLid=smoothstep(.005,.014,-position.y);
          cover*=1.-.84*lowerLid;
          ink=mix(ink,base*vec3(.77,.74,.71),lowerLid*.58);
        #endif
        #ifdef BAND
          // A narrow recessed seam where the swivel enters the headband.
          float joint=exp(-pow(abs(position.y-.0355)/.00086,2.));
          float slider=smoothstep(.073,.086,abs(position.x))*(1.-smoothstep(.038,.056,position.y));
          vec3 graphite=vec3(.184,.181,.179)*(.78+.34*diffuse+.21*rim);
          ink=mix(ink,graphite,.51*slider);
          ink*=1.-.19*joint*slider;
        #endif
        ink*=1.-.091*audio-.184*frame;
        ink*=mix(vec3(1.),vec3(1.01,.997,.954),skin);

        // Keep chroma tied to the material while the lights change its value.
        vec3 tint=vec3(1.);
        float weight=0.;
        #ifdef SCALP
          vec3 skinPoint=position/.0002;
          float facial=smoothstep(112.,284.,skinPoint.z);
          float forehead=facial*smoothstep(64.,145.,skinPoint.y)*(1.-smoothstep(228.,320.,skinPoint.y));
          float cheekPlane=facial*smoothstep(48.,112.,abs(skinPoint.x))*
            smoothstep(45.,104.,-skinPoint.y)*(1.-smoothstep(195.,285.,-skinPoint.y));
          float lowAngle=smoothstep(.02,.4,-normalMatrix[1].z);
          ink*=1.-.026*forehead-.145*cheekPlane*lowAngle;
          tint=tintAt(skinPoint);
          weight=.69*mix(.65,1.,smoothstep(.08,.22,ink.r));
        #endif
        #ifdef STRAND_LIGHTING
          tint=vec3(1.,.923,.871);
          weight=0.71;
        #endif
        if(audio>0. || frame>0. || lens>0.){
          tint=mix(vec3(.99,1.,1.01),vec3(1.,.841,.742),frame);
          tint=mix(tint,vec3(1.,.518,.235),lens);
          ink*=1.-.215*lens;
          weight=mix(.62,0.8,lens);
        }
        ink=tintLight(ink,tint,weight);
        #ifdef SCALP
          // Separate the broad diffuse plane from the narrower key light.
          float keyMask=keyArea(skinPoint);
          float peakLight=smoothstep(.23,.50,ink.r);
          ink+=keyMask*(vec3(.082,.089,.092)*peakLight-.018);
          ink*=browLightGain(skinPoint);
          float turnLight=smoothstep(.04,.55,abs(normalMatrix[0].z))*keyArea(skinPoint);
          ink=tintLight(ink,vec3(1.,.86,.75),.38*turnLight);
          float headOn=smoothstep(.82,.99,normalMatrix[2].z);
          ink=tintLight(ink,vec3(1.,.75,.55),.32*headOn*keyMask);
          ink=tintLight(ink,vec3(1.,.67,.43),.43*cheekPlane);
          // Warm the diffuse planes while leaving the bright cores alone.
          float diffuseSkin=facial*headOn*(1.-smoothstep(.32,.62,ink.r));
          ink*=1.+diffuseSkin*vec3(.008,-.016,-.064);
          ink+=vec3(.038,.025,.012)*cheekPlane*smoothstep(.13,.38,ink.r);
          #ifdef SURFACE_SAMPLES
            // Recover the fitted light and shadow after sculpting the
            // features. Use the surface pigment's luminance, retaining
            // the skin tint and the normal-dependent light on the mesh.
            float fitted=_pigment.a*facial*smoothstep(-425.,-318.,skinPoint.y)
              *(1.-smoothstep(195.,289.,skinPoint.y));
            float resolved=smoothstep(.82,1.,density*2.6/size);
            float blend=fitted*resolved*mix(.54,.82,detail);
            const vec3 luma=vec3(.299,.587,.114);
            float tone=dot(ink,luma);
            float sampleTone=dot(albedo,luma);
            float ratio=clamp((sampleTone+.035)/(tone+.035),.52,1.52);
            ink*=mix(1.,ratio,blend);
          #endif
        #endif
        ink*=mix(vec3(1.),vec3(.89,.88,.87),frame*(1.-smoothstep(.19,.50,ink.r)));
        ink=tintLight(ink,vec3(1.,.93,.86),frame*smoothstep(.17,.49,ink.r)*.64);
        // A narrow reflection along the upper, forward-facing acetate lip.
        float topLip=smoothstep(.002,.013,position.y)*smoothstep(.039,.065,position.z);
        ink+=frame*topLip*vec3(.12,.12,.11)*smoothstep(.36,.91,normal.y);
        float innerRim=(1.-smoothstep(.009,.019,abs(position.x)))*smoothstep(.001,.013,-position.y);
        ink*=1.-frame*(.055+.32*innerRim+.13*(1.-topLip));
        ${pass === "unlit" ? "ink=pow(color.rgb,vec3(.4545));" : ""}
        gl_Position=projectionMatrix*eye;
      }`,
    fragmentShader: `
      varying float cover, sampleBlend;
      varying vec3 pos, weights, ink;
      varying vec2 plane;
      #ifdef AMBER_LENS
        varying float frontalLight;
      #endif
      #if defined(SCALP) && defined(SURFACE_SAMPLES)
        varying vec3 sourceLight;
      #endif
      uniform sampler2D tile;
      uniform float grain, size, density, frame, lens, audio, zoomFilter;
      uniform vec3 layers;

      ${skinResponse}
      // Correct elliptical footprints where the projected plane stretches.
      // Use the area-preserving part of its Jacobian to keep the dots round.
      float dotField(vec2 st, float bias){
        vec4 field=texture2D(tile,st,bias);
        vec2 dx=dFdx(st),dy=dFdy(st);
        float area=max(1.e-10,abs(dx.x*dy.y-dx.y*dy.x));
        vec2 delta=(field.gb-.5*field.r)*(1./.896)/max(field.r,.05);
        vec2 normal=vec2(delta.y,-delta.x);
        vec2 v=vec2(dot(dx,normal),dot(dy,normal));
        float corr=dot(v,v)/area-dot(delta,delta);
        float skew=(dot(dx,dx)+dot(dy,dy))/area;
        float conf=(1.-smoothstep(2.7,5.8,skew))*smoothstep(.008,.10,field.r);
        float dotValue=field.r*exp(clamp(-17.*corr,-2.5,1.55)*conf*0.900);
        float engraved=smoothstep(.9,1.8,density*2.6/size);
        #ifdef SCALP
          // Use the round impression on exposed skin when the secondary
          // elongated impression would connect neighbouring dot centres.
          float faceGrain=smoothstep(.55,1.2,pos.z)*smoothstep(-1.1,-.72,pos.y)*
            (1.-smoothstep(1.,1.4,pos.y));
          return mix(dotValue,field.a,mix(.085+.072*engraved,0.,engraved*faceGrain));
        #else
        return mix(dotValue,field.a,.085+.072*engraved);
        #endif
      }
      float points(vec3 p, vec3 w) {
        // Preserve bright centres while still filtering oblique surfaces.
        float bias=mix(-.64,-.696,smoothstep(1.6,2.6,size))-.145*smoothstep(1.2,2.25,2.6*density/size);
        return w.x*dotField(p.yz,bias)+
               w.y*dotField(p.zx,bias)+
               w.z*dotField(p.xy,bias);
      }
      void main(){

        vec3 dx=dFdx(pos),dy=dFdy(pos);
        vec3 face=abs(normalize(cross(dx,dy)));
        vec3 base=mix(weights,face,0.340);
        vec3 w=base*base;
        w*=w;w*=w;

        vec3 squared=dx*dx+dy*dy;
        vec3 lengths=squared.yzx+squared.zxy;
        vec3 alignment=2.*abs(cross(dx,dy))/max(vec3(1.e-11),lengths);
        // Near a silhouette, favour the least foreshortened projection.
        // If all three collapse, sample the tangent view of the same tile
        // instead of leaving a streak of the flat average colour.
        vec2 gx=dFdx(plane),gy=dFdy(plane);
        float pixel=dot(gx,gx)+dot(gy,gy);
        vec3 stretch=lengths/max(1.e-12,pixel);
        w=(w+.006)*smoothstep(vec3(.65),vec3(.925),alignment)*
          (1.-smoothstep(vec3(1.12),vec3(2.1),stretch));
        float total=w.x+w.y+w.z;
        float edge=1.-smoothstep(.0005,.008,total);
        w/=max(.00001,total);
        float contrast=inversesqrt(max(.56,dot(w,w)));
        vec3 uv=pos+.0013*sin(29.*pos.yzx)+.0011*sin(44.*pos.zxy);
        vec3 p=uv*layers.x;

        float mask=points(p,w);
        if(layers.y>0.)mask=mix(mask,points(p*1.41421356,w),layers.y);
        vec2 grazing=plane*layers.x;
        gx*=layers.x;gy*=layers.x;
        if(edge>0.){
          float bias=mix(-.64,-.696,smoothstep(1.6,2.6,size))-.145*smoothstep(1.2,2.25,2.6*density/size);
          float lod=10.+.5*log2(max(dot(gx,gx),dot(gy,gy)))+bias;
          float grainEdge=textureLod(tile,grazing,lod).r;
          if(layers.y>0.)grainEdge=mix(grainEdge,textureLod(tile,grazing*1.41421356,lod+.5).r,layers.y);
          mask=mix(mask,grainEdge,edge);
          contrast=mix(contrast,1.,edge);
        }
        // Subtract the average coverage of the tile before adjusting
        // contrast so the underlying lighting follows the sculpt.
        float dotMask=(mask-0.15893)*1.563*contrast*layers.z;
        // Independent patterns lose contrast where they overlap. Correct
        // the variance there, keeping the average brightness steady while
        // turning through the first degrees and at high pixel density.
        float wide=smoothstep(1.6,2.6,size);
        float overlap=cover*(1.-cover);
        if(lens==0. && frame==0.) overlap*=${pointShare};
        // As zoom separates the source points the fine grains become
        // visible in their own right and need less contrast compensation.
        float separated=smoothstep(1.,1.2,2.6*density/size);
        float gain=mix(1.55,.22,separated);
        dotMask *= 1.+mix(gain+1.07*(1.-separated),2.12-.94*separated,wide)*overlap;
        // Restore the grain variance lost in the blend between the two layers.
        dotMask *= 1.+.32*overlap*(1.-separated);
        float level=.919+.026*wide-mix(.86,.07,separated)*overlap*(1.-wide);
        // A wider, softer footprint at native size. Restore the finer
        // pattern at inspection distance rather than enlarging the gaps.
        float intensity=mix(4.59+1.14*separated,2.82+.26*separated,wide);
        intensity*=mix(0.945,1.,max(wide,separated));
        // Rims need their own contact line even between widely spaced dots.
        intensity*=1.-.245*frame-.171*audio-.096*lens;
        float solid=1.-wide;
        float closeUp=smoothstep(1.,1.7,density*2.6/size);
        float compact=(1.-smoothstep(.64,.82,density))*(1.-closeUp);
        level-=(.105+compact*2.17)*solid*overlap*(1.-closeUp);
        intensity*=1.+.25*solid*overlap*(1.-closeUp);
        float macro=smoothstep(1.35,3.6,2.6*density/size);
        // Recover bright centres when close zoom exposes the material.
        intensity*=1.+solid*(.16+macro*.027)*(.86+.14*separated);
        level+=solid*(.014+.041*macro);
        // During the mip crossfade, neighbouring grains contribute to
        // the same pixel. Compensate for their higher diffuse floor.
        level-=solid*closeUp*(1.-macro)*.11;
        intensity*=1.+solid*closeUp*(1.-macro)*.135;
        intensity*=1.+closeUp*(.11+.055*wide);

        level-=solid*(.015+.07*audio+.037*frame)*(1.-cover);
        level*=1.+.03*frame+.015*lens;
        level-=overlap*(1.-separated)*mix(1.156,0.484,wide);
        // On a small screen several dots share each pixel. Match their
        // combined light on the areas revealed by a turn.
        float packedDots=clamp(size/(density*2.6)-1.,0.,1.1);
        level+=1.42*packedDots;
        #if defined(SCALP) || defined(BEARD)
          // Include overlap along both axes on the curved skin and beard.
          // The correction vanishes as soon as the dots resolve separately.
          level+=1.42*packedDots*packedDots;
        #endif
        // Broad areas under the jaw lose contrast when the cut is seen
        // edge-on. Keep the particle energy uniform at small scales.
        #ifdef SCALP
          float baseEdge=smoothstep(.094,.121,(-pos.y-.34*pos.z)*${tileWidth});
          level-=.58*baseEdge*packedDots;
          // Recover the grain between projected samples as the cheek turns.
          float exposed=smoothstep(.68,1.33,pos.z)*(1.-smoothstep(.32,1.,cover));
          intensity*=1.+.14*exposed*wide*(1.-separated)+.25*baseEdge;
          // The projected dots and surface grain are independent. Recover
          // contrast lost when both contribute to the same skin patch.
          float sharedGrain=sampleBlend*(1.-sampleBlend);
          intensity*=inversesqrt(1.-1.55*sharedGrain*exposed);
        #endif
        #if defined(SCALP) || defined(BEARD)
          // The extra diffuse coverage would otherwise wash the stipple
          // out of the beard and neck as the portrait shrinks.
          intensity*=1.+.22*packedDots;
        #else
          intensity*=1.-.31*packedDots;
        #endif
        #ifdef STRAND_LIGHTING
          // At high pixel density the directional strand highlights
          // already separate neighbouring curls. Avoid doubling their
          // contrast with the independent dot pattern.
          intensity*=mix(1.16,.94,wide*(1.-separated));
        #endif
        dotMask*=1.+(.37-.15*wide)*(1.-separated)*smoothstep(.18,.63,cover);
        vec3 colour=ink*(level+grain*intensity*dotMask)*vec3(.991,1.002,1.027);
        #ifdef SCALP
          // Follow the growth direction of the hair on the back of the head.
          vec3 q=pos*220.;
          float fade=smoothstep(146.,302.,-q.z)*smoothstep(-340.,-160.,q.y+23.*sin(q.x*.029)+7.*sin(q.x*.103))*
                      (1.-smoothstep(28.,139.,q.y))*(1.-smoothstep(.108,.249,ink.r));
          vec2 root=q.xy+vec2(5.*sin(q.y*.071+q.x*.04)+3.*sin(q.x*.072-q.y*.041),q.z*.32);
          float gleam=texture2D(tile,root*vec2(.0024,.00073),-.42).r;
          float strand=texture2D(tile,root*.00073,.08).r;
          // Overlap short waves with the longer locks above the ears.
          vec2 swirl=root*.00044;
          float lock=texture2D(tile,swirl,-.55).r;
          vec2 sweep=vec2(root.x+8.*sin(q.y*.052+q.z*.063),root.y);
          float flyaway=texture2D(tile,sweep*vec2(.0028,.00066),-.38).r;
          float tuft=(.21+1.19*strand)*smoothstep(.065,.66,gleam)
            +(.09+.85*lock)*smoothstep(.13,.69,flyaway);
          colour+=vec3(.93,.781,.641)*fade*.46*(.094+tuft)*max(0.,.62+1.9*dotMask);
        #endif
        // Reserve a soft luminous core for the highlights of the bevel.
        float bevelShine=smoothstep(.35,.65,ink.r);
        colour+=frame*vec3(.081,.095,.11)*bevelShine*(.42+smoothstep(.10,.70,dotMask));
        // Maintain the hue of warm highlights where several grains overlap.
        float excess=max(colour.r-1.,0.);
        vec3 compressed=colour/(1.+excess);
        float white=1.-1./(1.+excess*.7);
        colour=mix(colour,mix(compressed,vec3(1.,.90,.78),.34*white),.79);
        #ifdef SCALP
          float front=smoothstep(.55,1.33,pos.z);
          float rolloff=front*smoothstep(.47,.85,colour.g);
          colour=mix(colour,min(colour,vec3(1.,.867,.734)),rolloff*.87);
        #endif
        // Let the diffuse part of each particle continue through its falloff.
        vec3 skylight=ink*vec3(1.,.96,.92);
        float surfaceShine=(1.-wide)*(1.-separated)*(1.-smoothstep(.14,.48,cover));
        float ambient=.15*surfaceShine+(.136*frame+.16*audio+.086*lens)*(1.-.32*wide)+0.016*(1.-wide);
        colour=mix(max(vec3(.054),colour),skylight,ambient);
        // Roll off the brightest headphone grains without dimming the seams.
        colour*=1.-.14*audio*smoothstep(.42,.92,colour.g);
        colour*=1.-.13*packedDots*smoothstep(.65,1.2,colour.r);
        colour+=vec3(.012,.009,.006)*smoothstep(.33,.58,dotMask);
        float diffuse=dot(colour,vec3(.299,.587,.114));
        float excessWarmth=smoothstep(.18,.43,colour.r-colour.b);
        colour=mix(colour,vec3(diffuse),(.028-.015*lens)*excessWarmth);
        // Compress the core after the ambient and glint contributions.
        // A grain can extend beyond the display gamut even on a matte face.
        #ifdef SCALP
          colour*=1.+.016*(1.-wide)*front*(1.-separated);
          float warmth=front*smoothstep(.55,.88,colour.g);
          float highlight=max(0.,colour.r-.63);
          float midtone=smoothstep(.09,.29,colour.r)*(1.-smoothstep(.38,.64,colour.r));
          colour*=1.+front*midtone*vec3(.052,.023,-.013);
          colour/=1.+(.68+.2*closeUp)*front*highlight*highlight;
          colour.gb*=1.-front*warmth*vec2(.012+.021*closeUp,.033+.016*closeUp);
          colour=mix(colour,min(colour,vec3(1.,.844,.702)),warmth);
        #endif
        // At one device pixel per CSS pixel the texture filter averages
        // neighbouring flecks. Increase their separation about the local
        // diffuse level without moving the centres or changing mip levels.
        float recovery=(1.-wide)*smoothstep(1.35,2.85,density*2.6/size);
        float pivot=max(.12,dot(ink,vec3(.299,.587,.114)));
        float value=dot(colour,vec3(.299,.587,.114));
        float headroom=1.-smoothstep(.54,.82,value);
        float detailGain=clamp((value-pivot)/max(.08,value),-.85,.65);
        colour*=1.+.76*recovery*headroom*detailGain;
        // Preserve a diffuse base between flecks when the grain grid
        // separates at close range on a standard-density display.
        float backing=((1.-wide)*.12+(.04+.085*wide)*closeUp)*(1.-cover);
        colour=max(colour,ink*backing);
        // Maintain the energy of the fine grains at high pixel density.
        colour*=1.-(.022+.024*(1.-separated))*wide*(1.-.8*packedDots);
        // Integrate a small fraction of the grain into its local diffuse
        // colour where both the source dots and fine grains are resolved.
        colour=mix(colour,ink,.025*wide*(1.-separated)*(1.-cover));
        // On dense displays the source dots cover less area as the camera
        // moves in. Restore the diffuse floor without widening their cores.
        colour+=wide*macro*.083*ink*smoothstep(.08,.26,value)*(1.-smoothstep(.36,.72,value));
        colour*=1.+wide*macro*.14*detailGain;
        colour*=1.-.075*solid*macro*smoothstep(.53,.91,value);
        #ifdef SCALP
          // Project onto the cut itself, where there are no source samples.
          // A tilted tangent plane carries the same grain under the nape.
          vec3 neck=pos*220.;
          float depth=-neck.y-.34*(neck.z+153.);
          float cut=smoothstep(520.,590.,depth)*smoothstep(.54,.85,face.y);
          vec2 tangent=vec2(p.x,(p.z-.34*p.y)*.947);
          // Coarser grains remain visible even when the base is foreshortened.
          float fleck=dotField(tangent*.72,-.78);
          if(layers.y>0.) fleck=mix(fleck,dotField(tangent*1.018234,-.78),layers.y);
          float radius=length((neck.xz-vec2(6.,-139.))/vec2(270.,220.));
          float bounce=.49+.51*smoothstep(.10,.74,radius)-.35*smoothstep(.74,1.03,radius);
          // Modulate the lit neck instead of replacing its diffuse colour.
          vec3 stipple=ink*bounce*max(.10,1.+4.25*(fleck-.159)*layers.z);
          colour=mix(colour,stipple,cut*.78);
        #endif
        #ifdef STRAND_LIGHTING
          colour*=vec3(.941,.923,.906)*(.95+.055*smoothstep(.08,.31,value));
        #endif
        #ifdef AMBER_LENS
          // Keep the coating smooth at the centre and denser at the rim.
          vec2 offset=vec2(abs(pos.x*220.-7.)-146.,pos.y*220.+35.);
          float centre=(1.-smoothstep(56.,121.,abs(offset.x)))*
                       (1.-smoothstep(26.,83.,abs(offset.y)));
          float lowerLens=smoothstep(4.,66.,-offset.y);
          vec3 smoke=vec3(.084,.071,.053)+ink*.035*(1.-centre);
          colour=mix(colour,smoke,.45+.47*centre+.07*lowerLens);
        #endif
        #ifdef EYELIDS
          // Keep the lid crease dimmer than the corneal reflection.
          colour/=1.+.82*max(0.,colour.r-.30);
          colour=mix(colour,ink,.27*smoothstep(.11,.32,-pos.y));
        #endif
        #ifdef SCALP
          // Dense close-ups reveal bright grain cores previously averaged
          // with their neighbours. Compress RGB together to preserve hue.
          float peak=max(colour.r,max(colour.g,colour.b));
          float shoulder=max(0.,peak-.69);
          // Preserve saturated flecks and compress only near-neutral peaks.
          float glare=smoothstep(.49,.77,min(colour.g,colour.b));
          colour/=1.+mix(.09+.57*glare,.66,wide)*closeUp*front*shoulder;
          // Separate midtones at normal scale without lifting dark pores.
          float relief=smoothstep(.11,.48,value)-.32;
          colour*=1.+.09*front*relief*(1.-closeUp)*(1.-smoothstep(.65,.85,value));
        #endif
        // Keep the fine bright dots on the bridge within the display gamut.
        float bridgeZone=(1.-smoothstep(.13,.43,abs(pos.x-.032)))*smoothstep(1.24,1.62,pos.z);
        float brightCore=max(0.,dot(colour,vec3(.299,.587,.114))-.72);
        colour/=1.+closeUp*bridgeZone*brightCore*.93;
        #ifdef EYES
          // Keep an unbroken iris and one highlight behind the lens.
          colour=mix(colour,ink,.68+.32*smoothstep(.48,.78,ink.g));
        #endif
        // Keep deep shadows close to the charcoal field while preserving
        // highlight colour and the centres of the original point samples.
        float light=dot(colour,vec3(.299,.587,.114));
        float toe=smoothstep(.05,.105,light)*(1.-smoothstep(.105,.27,light));
        colour*=1.-.14*toe*(1.-lens)*wide;
        gl_FragColor=vec4(mix(max(vec3(.054),colour),vec3(.063),cover),1.);
        #ifdef AMBER_LENS
          // Light the backing with the lens's own amber pigment and grain.
          // The coating reflects the room but never samples the face behind it.
          float backingWeight=(.16+(.32-.085*lowerLens)*centre)*(1.-.43*centre)*
            (1.-.55*cover*(1.-centre))*smoothstep(.045,.31,abs(pos.x));
          vec3 lensLight=mix(vec3(.185,.150,.130),vec3(.264,.204,.163),frontalLight);
          vec3 amberBacking=(lensLight+.20*ink)*(1.+.90*dotMask);
          gl_FragColor.rgb=mix(gl_FragColor.rgb*.65,amberBacking,backingWeight);
        #endif
        #ifdef SCALP
          // The exposed mesh carries more yellow than the frontal dots.
          // Reduce its chroma without changing linear luminance.
          float skinBand=smoothstep(140.,278.,q.z)*smoothstep(-253.,-176.,q.y)
                        *(1.-smoothstep(215.,302.,q.y));
          // The cheek and throat have warmer diffuse pigment than the
          // nose and forehead. Balance only the exposed surface there.
          float cheekTone=smoothstep(61.,131.,abs(q.x-7.))*smoothstep(132.,158.,-q.y)*
            (1.-smoothstep(211.,291.,-q.y))*smoothstep(142.,264.,q.z);
          float throatTone=smoothstep(340.,470.,-q.y)*smoothstep(-275.,-65.,q.z)*
            (1.-smoothstep(164.,302.,q.z));
          float uncovered=1.-smoothstep(.08,.58,cover);
          float compressedFill=smoothstep(0.,.25,packedDots);
          float balance=(mix(.18,.30,compressedFill)*skinBand+
            mix(.06,.10,compressedFill)*cheekTone+.20*throatTone)*uncovered;
          if(balance>0.) {
            vec4 linearSkin=sRGBTransferEOTF(min(vec4(1.),gl_FragColor));
            float skinY=dot(linearSkin.rgb,vec3(.2126,.7152,.0722));
            linearSkin.rgb=mix(linearSkin.rgb,vec3(skinY),balance);
            gl_FragColor.rgb=sRGBTransferOETF(linearSkin).rgb;
          }
          // Keep reflected light in the lip detail. Across the cheeks
          // the fitted pigment already carries most of the diffuse light.
          float mouthTone=smoothstep(213.,266.,-q.y)*(1.-smoothstep(308.,358.,-q.y))*
            (1.-smoothstep(107.,175.,abs(q.x-7.)))*smoothstep(282.,363.,q.z);
          float cheekFill=mix(.26,1.,compressedFill)*cheekTone;
          float diffuseFloor=(.30+.70*cover)*max(cheekFill,mouthTone)*smoothstep(.06,.40,ink.r);
          gl_FragColor.rgb+=vec3(.108,.078,.063)*diffuseFloor;
          #ifdef SURFACE_SAMPLES
            // The fitted diffuse light belongs to the surface. Changing
            // point coverage during a turn must not switch it off.
            float faceLight=smoothstep(191.,327.,q.z)*smoothstep(-359.,-274.,q.y)
              *(1.-smoothstep(216.,306.,q.y));
            float fillLight=mix(.018,.055,max(mouthTone,compressedFill));
            gl_FragColor.rgb+=fillLight*faceLight*sourceLight;
          #endif
          gl_FragColor.rgb=finishSkin(gl_FragColor.rgb,q);
        #endif
        #if defined(SCALP) || defined(BEARD)
          // The fine grain takes over as the source samples separate.
          // Return some of its contrast to the local diffuse tone instead
          // of darkening gaps or changing the diameter of the source dots.
          float resolvedGrain=1.-(1.-zoomFilter)*(1.-.16*separated);
          vec3 diffuseTone=mix(ink,vec3(.063),cover);
          gl_FragColor.rgb=mix(gl_FragColor.rgb,diffuseTone,solid*resolvedGrain);
        #endif
        #if defined(SCALP) && defined(SURFACE_SAMPLES)
          // As the mesh takes over from the photo, carry the same warm
          // highlight across the bridge and brow into the temples.
          float nosePlane=smoothstep(349.,435.,q.z)*
            (1.-smoothstep(29.,94.,abs(q.x-7.)))*
            (1.-smoothstep(142.,201.,-q.y));
          float cheekPlane=smoothstep(50.,112.,abs(q.x-7.))*
            (1.-smoothstep(238.,318.,abs(q.x-7.)))*
            smoothstep(177.,302.,q.z)*smoothstep(57.,116.,-q.y)*
            (1.-smoothstep(200.,269.,-q.y));
          float portraitSkin=max(nosePlane,cheekPlane);
          float browPlane=smoothstep(48.,108.,q.y)*(1.-smoothstep(208.,282.,q.y))*
            smoothstep(106.,256.,q.z);
          float templePlane=smoothstep(174.,254.,abs(q.x-7.))*smoothstep(48.,178.,q.z)*
            (1.-smoothstep(96.,209.,abs(q.y)));
          float chromaWeight=max(.72*nosePlane,max(.52*browPlane,.38*templePlane));
          vec3 skinRGB=skinChroma(gl_FragColor.rgb,chromaWeight);
          // Stop changing diffuse gain when the projected sample blend
          // finishes. The grain can still change scale beyond this point.
          float resolvedSkin=smoothstep(1.,1.42,2.6*density/size);
          skinRGB*=1.-(.105*cheekPlane+.045*nosePlane)*(1.-.66*resolvedSkin);

          // sampleBlend is the interpolation of the two dot styles, not
          // the area they cover. After the diameter cap, dot coverage
          // declines with inverse projected area. Leave the uncovered
          // fraction lit, including the gaps between the two patterns.
          float footprint=min(1.,size/(2.6*density));
          float transition=sampleBlend*(1.-sampleBlend);
          float area=sampleBlend*footprint*footprint;
          float missing=sampleBlend-area+.32*transition*nosePlane;
          float coveredArea=max(0.,sampleBlend-portraitSkin*missing);
          gl_FragColor.rgb=mix(skinRGB,vec3(.063),coveredArea);
        #else
        // Replace the underlying grain only where the attached samples
        // carry the source image. Keep writing depth behind the glasses.
        gl_FragColor.rgb=mix(gl_FragColor.rgb,vec3(.063),sampleBlend);
        #endif
        ${pass === "constant" ? "gl_FragColor.rgb=vec3(.063);" : ""}
        ${pass === "solid" ? "gl_FragColor=vec4(vec3(.5),1.);" : ""}
        ${pass === "unlit" ? "gl_FragColor.rgb=mix(ink,vec3(.063),cover);" : ""}
      }`,
  });
}
