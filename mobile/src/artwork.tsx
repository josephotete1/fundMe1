import { useId } from 'react';
import { View } from 'react-native';
import Svg, { Circle, Defs, Ellipse, G, LinearGradient, Path, Rect, Stop } from 'react-native-svg';
import { Copy } from './ui';
import { brand, useTheme } from './theme';

// Choose a contrasting mark and wordmark for the surface behind them.
export function Brand({ light = false, size = 42 }: { light?: boolean; size?: number }) {
  const { name } = useTheme();
  light = light || name === 'dark';
  return <View accessible accessibilityRole="image" accessibilityLabel="fundMe" style={{ flexDirection: 'row', alignItems: 'center', gap: size * 0.22 }}>
    <Svg width={size} height={size} viewBox="0 0 44 44" aria-hidden>
      <Rect width="44" height="44" rx="13" fill={light ? brand.sky : brand.navy} />
      <Path d="M9 30 16 13h7l-7 17z M20 30l7-17h8l-7 17z" fill={light ? brand.navy : brand.sky} />
    </Svg>
    <Copy style={{ fontSize: size * 0.94, lineHeight: size * 1.25, fontWeight: '800', letterSpacing: -size * 0.065,
      color: light ? brand.ice : brand.navy }}>fundMe</Copy>
  </View>;
}

const simFace = 'M64 24h81l49 49v137q0 16-16 16H64q-16 0-16-16V40q0-16 16-16Z';

/** Layered SIMs use the same silhouettes and contact geometry at every screen size. */
export function AirtimeArt({ width = 260 }: { width?: number }) {
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  return <Svg width={width} height={width * 0.85} viewBox="0 0 330 280" aria-hidden>
    <Defs>
      <LinearGradient id={id + 'face'} x1="0%" y1="0%" x2="95%" y2="100%">
        <Stop stopColor="#ECFAFF" /><Stop offset=".45" stopColor="#A2DEF7" /><Stop offset="1" stopColor="#65AAD5" />
      </LinearGradient>
      <LinearGradient id={id + 'chip'} x1="0%" y1="20%" x2="100%" y2="75%">
        <Stop stopColor="#9B7538" /><Stop offset=".21" stopColor="#E7CB87" /><Stop offset=".47" stopColor="#FFF1B3" />
        <Stop offset=".78" stopColor="#BC9553" /><Stop offset="1" stopColor="#F8DA90" />
      </LinearGradient>
      <LinearGradient id={id + 'back'} x1="0%" y1="100%" x2="80%" y2="0%">
        <Stop stopColor="#214C71" /><Stop offset=".6" stopColor="#3677A5" /><Stop offset="1" stopColor="#699BC0" />
      </LinearGradient>
    </Defs>
    <Ellipse cx="172" cy="250" rx="106" ry="12" fill="#08223D" opacity=".08" />
    <Ellipse cx="170" cy="248" rx="74" ry="6" fill="#08223D" opacity=".12" />
    <G transform="translate(10 2) rotate(-24 122 158)">
      <Path d={simFace} transform="translate(0 5)" fill="#173C59" />
      <Path d={simFace} fill={`url(#${id}back)`} stroke="#80A9C8" strokeWidth="1.5" />
      {Array.from({ length: 13 }, (_, i) => <Path key={i} d={`M55 ${78 + i * 8}q65 -30 132 2`} fill="none" stroke="#ACDDF3" opacity=".35" />)}
    </G>
    <G transform="translate(69 1) rotate(15 121 145)">
      <Path d={simFace} transform="translate(3 6)" fill="#3579A4" />
      <Path d={simFace} fill={`url(#${id}face)`} stroke="#E5F9FF" strokeWidth="2" />
      <Path d="M62 42h74M62 49h42" stroke="#477E9D" strokeWidth="2" strokeLinecap="round" />
      <G transform="translate(74 80)">
        <Rect x="-1" y="1" width="93" height="78" rx="13" fill="#678EA5" />
        <Rect width="92" height="76" rx="13" fill={`url(#${id}chip)`} stroke="#A3864E" strokeWidth="1.5" />
        <Path d="M0 24h20l9 9v11l-9 9H0m92-29H73l-10 9v11l10 9h19M31 0v15l11 12h9l10-12V0M31 76V61l11-12h9l10 12v15M0 38h28m36 0h28" stroke="#8D7747" strokeWidth="2" fill="none" />
        <Rect x="35" y="28" width="23" height="20" rx="6" fill="none" stroke="#B89A5D" />
      </G>
      <G fill="#2F617E">
        {[0, 1, 2, 3].map((bar) => <Rect key={bar} x={65 + bar * 8} y={204 - bar * 5} width="5" height={5 + bar * 5} rx="2" />)}
      </G>
      <Circle cx="173" cy="202" r="5" fill="none" stroke="#477E9D" strokeWidth="2"/>
    </G>
  </Svg>;
}

// Each iteration draws one curved line. The curves form the pattern behind the balance.
export function WalletLines() {
  return <Svg width="100%" height="100%" viewBox="0 0 600 290" preserveAspectRatio="xMaxYMid slice" aria-hidden>
    {Array.from({ length: 32 }, (_, i) => <Path key={i}
      d={`M${250 + i * 5} -40 C${560 + i * 4} ${-15 + i * 2}, ${270 + i * 6} ${185 + i * 2}, ${488 + i * 6} 328`}
      stroke="#9DD9F7" strokeWidth="1.1" opacity={0.15 + i * 0.009} fill="none" />)}
  </Svg>;
}

export function CornerWaves() {
  return <Svg width="100%" height="112" viewBox="0 0 400 112" preserveAspectRatio="none" aria-hidden>
    <Path d="M146 0H400V110Q253 72 146 0" fill="#D7EDF9" />
    <Path d="M201 0H400V80Q269 62 201 0" fill="#A6D8F3" />
    <Path d="M242 0H400V47Q322 39 242 0" fill="#74B3D8" />
    <Path d="M303 0H400V24Q354 27 303 0" fill={brand.steel} />
  </Svg>;
}

// The result screen passes the outcome to select the checkmark or the neutral symbol.
export function SuccessArt({ success = true }: { success?: boolean }) {
  return <Svg width={236} height={174} viewBox="0 0 236 174" aria-hidden>
    <Defs><LinearGradient id="success-circle" x1="0" y1="0" x2="1" y2="1"><Stop stopColor="#27DE54" /><Stop offset="1" stopColor="#00A15A" /></LinearGradient></Defs>
    {success && [[28,29,'#389EFF'],[62,8,'#8F50D4'],[182,16,'#FFC13E'],[211,70,'#5699FF'],[38,134,'#2ABD7C'],[193,135,'#FFC444'],[114,3,'#FFCA49'],[14,84,'#3099FF'],[155,27,'#855FD6'],[218,112,'#46C568']].map(([x,y,c],index) => <Rect key={index} x={Number(x)} y={Number(y)} width="5" height="9" rx="1" fill={String(c)} transform={`rotate(${index * 28} ${x} ${y})`} />)}
    <Circle cx="118" cy="87" r="56" fill={success ? 'url(#success-circle)' : '#EAEDF8'} />
    <Path d={success ? 'm91 86 19 19 39-42' : 'M95 87h46'} stroke={success ? '#FFF' : '#7382A4'} strokeWidth="11" strokeLinecap="round" strokeLinejoin="round" fill="none" />
  </Svg>;
}

export function ProgressArt() {
  return <Svg width={196} height={196} viewBox="0 0 196 196" aria-hidden>
    <Defs><LinearGradient id="progress-ring" x1="0" y1="0" x2="1" y2="1"><Stop stopColor="#87CEEB" /><Stop offset="1" stopColor="#326D9A" /></LinearGradient></Defs>
    <Circle cx="98" cy="98" r="77" fill="none" stroke="#DDE9EF" strokeWidth="13" />
    <Path d="M98 21A77 77 0 1 1 23 80" fill="none" stroke="url(#progress-ring)" strokeWidth="13" strokeLinecap="round" />
    <Path d="M80 117Q83 82 129 64Q132 109 94 126Z" fill="#F7FCFF" stroke="#234D70" strokeWidth="3.5" strokeLinejoin="round" />
    <Circle cx="111" cy="85" r="7" fill="#D0EBFA" stroke="#234D70" strokeWidth="3" />
    <Path d="m85 95-16 4-6 18 19-4M104 119l-1 17-17 9 2-23M77 128l-11 10M78 120l-17 15" stroke="#234D70" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" fill="none" />
  </Svg>;
}
