// @vitest-environment node
import { describe, it, expect, beforeAll } from 'vitest';
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import postcss, { type AtRule, type Root, type Rule } from 'postcss';
import tailwindcss from '@tailwindcss/postcss';

/**
 * Guards for the Tailwind 4 stylesheet, compiled the way `vite build` compiles it.
 *
 * Fonts: the app owns `--font-sans`/`--font-mono` (index.css `:root`, overridden
 * per theme), and Tailwind's `font-sans`/`font-mono` append 'Meshloom Marks', the
 * fallback for stacked combining marks no Windows font covers. The upgrade tool
 * wrote `--font-mono: var(--font-mono), 'Meshloom Marks'` as a plain theme
 * variable: a self-reference the app's `:root` overwrites, so the fallback
 * silently vanished from every `font-mono`.
 *
 * Layers: an unlayered rule beats every utility whatever its specificity. Only
 * overrides of unlayered third-party stylesheets may stay unlayered.
 */

const SRC = join(__dirname, '..');
const read = (name: string) => readFileSync(join(SRC, name), 'utf8');

let compiled: Root;

beforeAll(async () => {
  // `vite build` runs @tailwindcss/postcss with its default base, the frontend root.
  // The app itself never writes `font-sans`; ask for it so its font stack is checked.
  const result = await postcss([tailwindcss({ base: join(SRC, '..'), optimize: false })]).process(
    `${read('index.css')}\n@source inline('font-sans font-mono');`,
    { from: join(SRC, 'index.css') }
  );
  compiled = result.root;
}, 60000);

function declsFor(root: Root, selector: string, prop: string): string[] {
  const values: string[] = [];
  root.walkRules((rule: Rule) => {
    if (rule.selectors.includes(selector)) {
      rule.walkDecls(prop, (decl) => {
        values.push(decl.value);
      });
    }
  });
  return values;
}

describe('Tailwind font tokens', () => {
  it.each(['.font-sans', '.font-mono'])('%s ends with the Meshloom Marks fallback', (selector) => {
    const values = declsFor(compiled, selector, 'font-family');
    expect(values.length).toBeGreaterThan(0);
    for (const value of values) {
      expect(value).toMatch(/^var\(--font-(sans|mono)\), 'Meshloom Marks'$/);
    }
  });

  it('Preflight html and code fonts keep the fallback', () => {
    const vars = new Map<string, string>();
    compiled.walkDecls(/^--default-(mono-)?font-family$/, (decl) => {
      vars.set(decl.prop, decl.value);
    });
    expect(vars.get('--default-font-family')).toContain("'Meshloom Marks'");
    expect(vars.get('--default-mono-font-family')).toContain("'Meshloom Marks'");
  });

  it('no theme variable references itself', () => {
    const selfRefs: string[] = [];
    compiled.walkDecls(/^--/, (decl) => {
      if (decl.value.includes(`var(${decl.prop})`)) selfRefs.push(`${decl.prop}: ${decl.value}`);
    });
    expect(selfRefs).toEqual([]);
  });
});

describe('Tailwind 3 parity', () => {
  it('space-y keeps the Tailwind 3 sibling margin and neutralises the Tailwind 4 rule', () => {
    // Tailwind 4 puts the gap on the end margin of every child but the last, which an
    // inline <label> ignores. index.css restores the Tailwind 3 rule and makes the
    // reverse variable invalid on the children, so Tailwind's own margins compute to
    // zero. If Tailwind renames that variable, the neutralisation silently stops.
    expect(
      declsFor(compiled, '.space-y-2 > :not([hidden]) ~ :not([hidden])', 'margin-top')
    ).toEqual(['calc(var(--spacing) * 2)']);
    expect(declsFor(compiled, '.space-y-2 > *', '--tw-space-y-reverse')).toEqual(['none']);
    const core = declsFor(compiled, ':where(.space-y-2 > :not(:last-child))', 'margin-block-end');
    expect(core.length).toBeGreaterThan(0);
    for (const value of core) expect(value).toContain('var(--tw-space-y-reverse)');
  });

  it('text sizes keep length line heights, which inherit as lengths', () => {
    const vars = new Map<string, string>();
    compiled.walkDecls(/^--text-(xs|sm|base|lg)--line-height$/, (decl) => {
      vars.set(decl.prop, decl.value);
    });
    expect(vars.get('--text-xs--line-height')).toBe('1rem');
    expect(vars.get('--text-sm--line-height')).toBe('1.25rem');
  });

  it('every palette shade the app uses keeps its Tailwind 3 sRGB value', () => {
    const oklch: string[] = [];
    compiled.walkDecls(/^--color-[a-z]+-\d+$/, (decl) => {
      if (decl.value.startsWith('oklch')) oklch.push(decl.prop);
    });
    expect(oklch).toEqual([]);
  });
});

describe('cascade layers', () => {
  const THIRD_PARTY = /\.(leaflet-|maplibregl-|cm-|observer-reach-hop-label|neighbor-map-label)/;

  it.each(['index.css', 'themes.css', 'styles.css'])(
    '%s leaves only third-party overrides unlayered',
    (file) => {
      const root = postcss.parse(read(file));
      const unlayered: string[] = [];
      root.walkRules((rule: Rule) => {
        let parent = rule.parent;
        while (parent && parent.type !== 'root') {
          if (parent.type === 'atrule') {
            const name = (parent as AtRule).name;
            if (['layer', 'keyframes', 'theme', 'utility'].includes(name)) return;
          }
          parent = parent.parent;
        }
        if (!THIRD_PARTY.test(rule.selector)) unlayered.push(rule.selector);
      });
      expect(unlayered).toEqual([]);
    }
  );

  it('keeps no global margin/padding reset outside Preflight', () => {
    // Unlayered, `* { margin: 0; padding: 0 }` beat every p-, m- and space- utility.
    for (const file of ['index.css', 'themes.css', 'styles.css']) {
      const root = postcss.parse(read(file));
      root.walkRules('*', (rule) => {
        rule.walkDecls(/^(margin|padding)$/, (decl) => {
          throw new Error(`${file}: * { ${decl.prop} } duplicates Preflight`);
        });
      });
    }
  });
});

function rulesMatching(root: Root, fragment: string): Rule[] {
  const rules: Rule[] = [];
  root.walkRules((rule: Rule) => {
    if (rule.selector.includes(fragment)) rules.push(rule);
  });
  return rules;
}

describe('third-party CSS', () => {
  it('toast theme classes are important, above Sonner’s unlayered toast rule', () => {
    // Sonner injects `[data-sonner-toast][data-styled=true] { background; border;
    // color; box-shadow }` unlayered at runtime. Without `!` the layered utilities
    // lose and every toast turns into Sonner's own black box.
    const rules = rulesMatching(compiled, 'group-\\[\\.toaster\\]\\:');
    const props = new Set<string>();
    for (const rule of rules) {
      rule.walkDecls((decl) => {
        if (decl.prop.startsWith('--')) return;
        props.add(decl.prop);
        expect(decl.important, `${rule.selector} { ${decl.prop} }`).toBe(true);
      });
    }
    expect([...props].sort()).toEqual(['background-color', 'border-color', 'box-shadow', 'color']);
  });

  it('a toast description takes the colour of its toast, above Sonner’s own', () => {
    // Sonner's dark theme writes it in light grey, unreadable on the light theme's white toast.
    const rules = rulesMatching(compiled, 'group-\\[\\.toast\\]\\:text-inherit\\!');
    expect(rules).toHaveLength(1);
    expect(rules[0].nodes.map(String)).toEqual(['color: inherit !important']);
    const source = readFileSync(join(SRC, 'components/ui/sonner.tsx'), 'utf8');
    expect(source).toContain("description: 'group-[.toast]:text-inherit!'");
    expect(source).not.toContain('data-description:text-');
  });

  it('dialog motion only adds the delta to the centring translate', () => {
    // Tailwind 4 centres with the `translate` property; tailwindcss-animate's
    // keyframes animate `transform` on top of it. A half-size slide restates the
    // centring and starts the dialog a whole half-size away.
    const halfSlide = /slide-(in-from|out-to)-(left|right|top|bottom)-(1\/2|\[(4\d|50)%\])/;
    const offenders: string[] = [];
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) walk(path);
        else if (/\.tsx?$/.test(entry.name) && halfSlide.test(readFileSync(path, 'utf8')))
          offenders.push(relative(SRC, path));
      }
    };
    walk(join(SRC, 'components'));
    expect(offenders).toEqual([]);
    const enter: string[] = [];
    for (const rule of rulesMatching(compiled, '\\:slide-in-from-bottom-\\[2\\%\\]')) {
      rule.walkDecls('--tw-enter-translate-y', (decl) => {
        enter.push(decl.value);
      });
    }
    expect(enter).toEqual(['2%']);
  });
});

describe('content sources', () => {
  // Stays out of the build: test files are not scanned. Docker drops src/test/
  // and *.md, the release and packages build from the full checkout, so any
  // source outside index.html and the app code would make their CSS differ.
  const TEST_ONLY_CLASS = 'bg-[#123457]';

  it('index.css scans exactly index.html and the app sources', () => {
    const root = postcss.parse(read('index.css'));
    const atRules: string[] = [];
    root.walkAtRules(/^(import|source)$/, (rule) => {
      atRules.push(`@${rule.name} ${rule.params}`);
    });
    expect(atRules).toEqual([
      "@import 'tailwindcss' source(none)",
      "@source '../index.html'",
      "@source '.'",
      "@source not './test'",
      "@source not './**/*.test.{ts,tsx}'",
    ]);
  });

  it('emits no class that only a test or a doc mentions', () => {
    expect(rulesMatching(compiled, '.bg-\\[\\#123457\\]')).toEqual([]);
    expect(TEST_ONLY_CLASS).toBeTruthy();
    // AGENTS.md cites `text-[13px]` as the size never to use; automatic detection
    // turned that into a utility.
    expect(readFileSync(join(SRC, '..', 'AGENTS.md'), 'utf8')).toContain('text-[13px]');
    expect(rulesMatching(compiled, '.text-\\[13px\\]')).toEqual([]);
  });
});
