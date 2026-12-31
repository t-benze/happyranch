// eslint.config.js — flat-config replacement for .eslintrc.
//
// Mirrors web/DESIGN_SYSTEM.md §10 with two intentional deviations:
//
//   1. `eslint-plugin-react` exposes its flat preset at `react.configs.flat
//      .recommended`, not `react.configs.recommended`. The spec name is
//      suggestive; we use the flat-config one.
//
//   2. `tailwindcss/no-arbitrary-value` is scoped to features/patterns
//      only. The shadcn-derived primitives under `src/design-system/
//      primitives/` carry upstream-canonical arbitrary values (min-w-[8rem]
//      on popovers, bg-black/60 on dialog scrim, etc). Forbidding them in
//      the primitive layer would mean forking shadcn templates with no
//      design payoff — the design system's job is to contain those tokens
//      in one place, which is what /primitives/ already is. Patterns and
//      features stay strict.
//
// `eslint-plugin-tailwindcss@3.18.3` declares peer support for `tailwindcss
// ^4.0.0`; running this config against Tailwind v4 (`@theme`-based) works
// in our smoke tests. If a future plugin update breaks parser-level on v4
// CSS, the verify-script's hex-code grep is the load-bearing backstop.

import tseslint from "typescript-eslint";
import react from "eslint-plugin-react";
import reactHooks from "eslint-plugin-react-hooks";
import tailwind from "eslint-plugin-tailwindcss";
import path from "node:path";
import { ownedCopyPlugin } from './scripts/i18n-source-inventory.mjs';

const FEATURE_MARKER = `${path.sep}src${path.sep}features${path.sep}`;

function featureDomainForPath(filePath) {
  const normalized = path.resolve(filePath);
  const markerIndex = normalized.lastIndexOf(FEATURE_MARKER);
  if (markerIndex === -1) return null;
  return normalized
    .slice(markerIndex + FEATURE_MARKER.length)
    .split(path.sep)[0] || null;
}

function importedFeatureDomain(importerPath, specifier, cwd) {
  if (specifier.startsWith("@/features/")) {
    return featureDomainForPath(
      path.resolve(cwd, "src", specifier.slice("@/".length)),
    );
  }
  if (specifier.startsWith(".")) {
    return featureDomainForPath(path.resolve(path.dirname(importerPath), specifier));
  }
  return null;
}

const featureBoundariesPlugin = {
  rules: {
    "no-cross-feature-imports": {
      meta: {
        type: "problem",
        docs: {
          description: "prevent static imports and re-exports across feature domains",
        },
        schema: [],
        messages: {
          crossFeature:
            "Cross-feature static dependency forbidden: {{importer}} -> {{target}}. Share through @/lib, @/shared, @/design-system, or @/hooks.",
        },
      },
      create(context) {
        const importerPath = context.filename;
        const importerDomain = featureDomainForPath(importerPath);
        if (importerDomain == null) return {};

        function checkSource(sourceNode) {
          const specifier = sourceNode?.value;
          if (typeof specifier !== "string") return;
          const targetDomain = importedFeatureDomain(
            importerPath,
            specifier,
            context.cwd,
          );
          if (targetDomain == null || targetDomain === importerDomain) return;
          const importer = path
            .relative(context.cwd, importerPath)
            .split(path.sep)
            .join("/");
          context.report({
            node: sourceNode,
            messageId: "crossFeature",
            data: { importer, target: specifier },
          });
        }

        return {
          ImportDeclaration(node) {
            checkSource(node.source);
          },
          ExportNamedDeclaration(node) {
            checkSource(node.source);
          },
          ExportAllDeclaration(node) {
            checkSource(node.source);
          },
          TSImportEqualsDeclaration(node) {
            checkSource(node.moduleReference?.expression);
          },
        };
      },
    },
  },
};

// The page and hook share three public ref keys. Check each half locally.
// Lexical bindings distinguish the transcript from the inbox, rail and viewer.
const transcriptPosition = {
  meta: {
    type: "problem",
    schema: [],
    messages: {
      owner: "Route row and end movement through useTranscriptPosition. Return while preview is active or this pane has data-viewer-range. Remeasure real content after release.",
    },
  },
  create(context) {
    const page = context.filename.endsWith("ThreadsPage.tsx");
    const source = context.sourceCode;
    const reported = new Set();
    function report(node = source.ast) {
      if (!reported.has(node)) context.report({ node, messageId: "owner" });
      reported.add(node);
    }
    const nodes = new Map();
    const all = type => nodes.get(type);
    const single = items => items.length === 1 ? items[0] : undefined;
    function key(node) {
      const k = node?.property ?? node?.key;
      return k?.type === "Literal" ? k.value : !node?.computed ? k?.name : undefined;
    }
    const prop = (obj, name) => single(obj?.properties?.filter(p => key(p) === name) || [])?.value;
    const attr = (el, name) => single(el?.attributes.filter(a => a.name?.name === name) || [])?.value;
    const ancestor = (node, match) => source.getAncestors(node).reverse().find(match);
    const fn = node => ancestor(node, n => /^(ArrowFunctionExpression|FunctionExpression|FunctionDeclaration)$/.test(n.type));
    const fields = ["viewport", "content", "spacer"];

    // Resolve simple aliases and destructuring lazily. A callback can be
    // declared before the listener that identifies its event target.
    const bindings = new Map();
    const aliases = new Map();
    const roles = new Map();
    const receivers = new Set();
    const destructured = new Map();
    function bind(pattern, read) {
      if (pattern?.type === "Identifier" && bindings.has(pattern)) aliases.set(bindings.get(pattern), read);
      if (pattern?.type === "ObjectPattern") {
        for (const p of pattern.properties) {
          destructured.set(p, read);
          bind(p.value, () => member(read(), key(p)));
        }
      }
      if (pattern?.type === "ArrayPattern") {
        pattern.elements.forEach((p, i) => bind(p, () => member(read(), i)));
      }
    }
    function member(base, name) {
      if (base === "refs" && fields.includes(name)) return name + "Ref";
      if (name === "current" && typeof base === "string" && base.endsWith("Ref")) return base.slice(0, -3);
      if (base === "event" && name === "currentTarget") return "viewport";
      if (base === "entries" && typeof name === "number") return "entry";
      if (base === "entry" && name === "target") return "viewport";
      if (base === "spacer" && name === "style") return "spacerStyle";
      if (["props", "signals"].includes(base) && name === "viewerCurrent") return "preview";
      if (["viewport", "content", "spacer", "descendant"].includes(base) &&
          ["firstElementChild", "lastElementChild", "children", "parentElement"].includes(name)) return "descendant";
      if (base === "descendant" && typeof name === "number") return "descendant";
    }
    const resolving = new Set();
    function value(node) {
      if (!node || resolving.has(node)) return;
      if (["ChainExpression", "TSAsExpression", "TSNonNullExpression"].includes(node.type)) return value(node.expression);
      if (node.type === "ConditionalExpression" && node.consequent.value === null) return value(node.alternate);
      if (node.type === "MemberExpression") return member(value(node.object), key(node));
      if (node.type === "CallExpression" && ["querySelector", "closest"].includes(key(node.callee)) &&
          ["viewport", "content", "descendant"].includes(value(node.callee.object))) return "descendant";
      if (node.type === "ThisExpression" && receivers.has(fn(node))) return "viewport";
      if (node.type === "CallExpression" && node.callee.name === "useCallback") return value(node.arguments[0]);
      const id = bindings.get(node) || node;
      if (roles.has(id)) return roles.get(id);
      if (!aliases.has(id)) return id;
      resolving.add(node);
      const result = aliases.get(id)();
      resolving.delete(node);
      return result;
    }

    function handler(callback, role) {
      const target = value(callback);
      if (target?.params) {
        bind(target.params[0], () => role);
        if (role === "event" && target.type !== "ArrowFunctionExpression") receivers.add(target);
      }
      return target;
    }
    // A delegate can also be a direct wrapper such as () => reconcile().
    function delegate(callback, role) {
      const target = handler(callback, role);
      const body = target?.body;
      const stmt = body?.type === "BlockStatement" ? single(body.body) : null;
      const call = stmt?.expression ?? stmt?.argument ?? body;
      return call?.type === "CallExpression" ? value(call.callee) : target;
    }
    function checkPage(calls) {
      const jsx = all("JSXOpeningElement");
      const pane = single(jsx.filter(el => attr(el, "data-thread-pane") && fn(el)?.id?.name === "ThreadDetailTranscript"));
      const oneChild = el => single(el?.parent.children.filter(n => n.type === "JSXElement") || []);
      const content = oneChild(pane)?.openingElement;
      const list = oneChild(content);
      const spacer = list?.children.filter(n => n.type !== "JSXText" || n.value.trim()).at(-1)?.openingElement;
      const hook = single(calls.filter(c => value(c.callee) === "hook"));
      const mounted = single(jsx.filter(el => el.name.name === "ThreadDetailTranscript"));
      const hold = single(calls.filter(c => value(c.callee) === "hold"));
      const viewer = value(attr(mounted, "viewerCurrent")?.expression);
      const dialog = single(jsx.filter(el => el.name.name === "AttachmentViewer"));
      const visible = attr(dialog, "attachment")?.expression?.test?.left;
      if (pane) bind(fn(pane).params[0], () => "props");
      if (!hook || !pane || fn(hook) !== fn(pane) || !viewer || viewer !== value(visible) ||
          viewer !== value(hold?.arguments[0]) ||
          value(prop(hook.arguments[0], "viewerCurrent")) !== "preview") report(hook || pane);
      if (hook) roles.set(hook, "refs");
      if (!attr(pane, "className")?.value?.split(" ").includes("thread-transcript") ||
          !attr(content, "className")?.value?.split(" ").includes("thread-gutter") ||
          !spacer?.selfClosing || spacer.name.name !== "div" || attr(pane, "onScroll")) report(pane);

      const parts = [pane, content, spacer];
      for (const [i, el] of parts.entries()) {
        const ref = value(attr(el, "ref")?.expression);
        if (ref !== fields[i] + "Ref") report(el || pane);
        // Old page-local refs must still expose every offending operation.
        if (ref && typeof ref === "object") roles.set(ref, fields[i] + "Ref");
      }
      for (const el of jsx) {
        if (parts.includes(el)) continue;
        const ref = value(attr(el, "ref")?.expression);
        if (!ref) continue;
        if (fields.some(f => ref === f + "Ref")) report(el);
        if (pane && source.getAncestors(el).includes(pane.parent)) roles.set(ref, "descendantRef");
      }
      if (attr(pane, "onScroll")) handler(attr(pane, "onScroll").expression, "event");
    }
    function checkHook(calls) {
      const hook = single(all("FunctionDeclaration").filter(f =>
        f.id?.name === "useTranscriptPosition" && f.parent.type === "ExportNamedDeclaration"));
      const returned = hook && value(single(all("ReturnStatement").filter(r => fn(r) === hook))?.argument);
      const refs = fields.map(name => value(prop(returned, name)));
      if (!returned || new Set(refs).size !== 3 || refs.some(r => r?.type !== "CallExpression" ||
          value(r.callee) !== "ref" || fn(r) !== hook)) report(returned || hook);
      refs.forEach((ref, i) => { if (ref) roles.set(ref, fields[i] + "Ref"); });

      const listeners = calls.filter(c => key(c.callee) === "addEventListener" &&
        c.arguments[0]?.value === "scroll" && value(c.callee.object) === "viewport");
      const listener = single(listeners);
      const owner = delegate(listener?.arguments[1], "event");
      if (!owner?.body || owner.async || owner.generator) report(listener || hook);

      for (const type of ["ResizeObserver", "MutationObserver"]) {
        const observer = single(all("NewExpression").filter(n => n.callee.name === type));
        const targets = calls.filter(c => key(c.callee) === "observe" && value(c.callee.object) === observer);
        const delivery = delegate(observer?.arguments[0], "entries");
        const observes = role => targets.some(c => value(c.arguments[0]) === role);
        const filter = prop(targets[0]?.arguments[1], "attributeFilter");
        if (!observer || delivery !== owner || !observes("viewport") || (type === "ResizeObserver" ? !observes("content") :
            targets.length !== 1 || prop(targets[0]?.arguments[1], "attributes")?.value !== true ||
            single(filter?.elements || [])?.value !== "data-viewer-range")) report(observer || hook);
      }
      // Only the live copy refreshed by update(next) supplies the exclusion.
      const update = single(all("Property").filter(p => p.method && key(p) === "update"))?.value;
      const assignment = update && single(all("AssignmentExpression").filter(a =>
        fn(a) === update && value(a.right) === value(update.params[0]) && a.operator === "="));
      if (!assignment || !hook || value(assignment.left) !== value(hook.params[0])) report(update || hook);
      else roles.set(bindings.get(assignment.left), "signals");
      return owner;
    }

    // Only unconditional, leading returns in this same synchronous function
    // count. A check on a caller or another element cannot protect a write.
    function guarded(owner, node) {
      if (!owner || fn(node) !== owner || owner.async || owner.body?.type !== "BlockStatement") return false;
      let preview = false, marker = false;
      function exclusion(test) {
        if (test.type === "LogicalExpression" && test.operator === "||") {
          exclusion(test.left);
          exclusion(test.right);
        }
        if (key(test) === "viewerCurrent" && value(test.object) === "signals") preview = true;
        if (test.type === "CallExpression" && key(test.callee) === "hasAttribute" &&
            value(test.callee.object) === "viewport" && test.arguments[0]?.value === "data-viewer-range") marker = true;
      }
      for (const stmt of owner.body.body) {
        if (stmt.range[1] > node.range[0]) break;
        if (stmt.type === "VariableDeclaration" && stmt.kind === "const" &&
            stmt.declarations.every(d => value(d.init) === "viewport")) continue;
        if (stmt.type !== "IfStatement") break;
        const branch = stmt.consequent;
        if ((branch.type === "BlockStatement" ? branch.body.at(-1) : branch)?.type !== "ReturnStatement") break;
        exclusion(stmt.test);
        if (preview && marker) return true;
      }
      return false;
    }

    function checkOperations(owner) {
      let writes = 0, resizes = 0;
      function inspect(node, receiver, name) {
        const parent = node.parent;
        const write = (parent.type === "AssignmentExpression" && parent.left === node) ||
          parent.type === "UpdateExpression";
        const inOwner = () => guarded(owner, node);
        if (["viewport", "content"].includes(receiver) && name === "scrollHeight" && !inOwner()) report(node);
        if (receiver === "viewport" && name === "scrollTop" && write) {
          writes++;
          if (!inOwner() || parent.operator !== "=" || writes > 1) report(node);
        }
        if (receiver === "spacerStyle" && name === "height" && write) {
          const cleanup = key(fn(node)?.parent) === "disconnect" && parent.operator === "=" &&
            parent.right.value === "" && node.object?.object?.type === "Identifier";
          if (!cleanup) {
            resizes++;
            if (!inOwner() || parent.operator !== "=") report(node);
          }
        }
        if (["viewport", "content", "spacer", "descendant"].includes(receiver) &&
            ["scroll", "scrollBy", "scrollTo", "scrollIntoView"].includes(name) &&
            (node.type === "Property" || parent.type === "CallExpression" && parent.callee === node)) report(node);
      }
      for (const node of all("MemberExpression")) inspect(node, value(node.object), key(node));
      for (const [p, read] of destructured) inspect(p, read(), key(p));
      if (!page && (!writes || !resizes)) report(owner?.body);
    }

    function check() {
      for (const scope of source.scopeManager.scopes) {
        for (const variable of scope.variables) {
          for (const id of variable.identifiers) bindings.set(id, variable);
          for (const ref of variable.references) bindings.set(ref.identifier, variable);
        }
      }
      for (const spec of all("ImportSpecifier")) {
        const from = spec.parent.source.value;
        if (from === "./useTranscriptPosition" && spec.imported.name === "useTranscriptPosition")
          roles.set(bindings.get(spec.local), "hook");
        if (from === "./useViewerFullscreen" && spec.imported.name === "useViewerScrollRange")
          roles.set(bindings.get(spec.local), "hold");
        if (from === "react" && spec.imported.name === "useRef") roles.set(bindings.get(spec.local), "ref");
      }
      for (const f of all("FunctionDeclaration")) if (f.id) roles.set(bindings.get(f.id), f);
      for (const decl of all("VariableDeclarator")) bind(decl.id, () => value(decl.init));
      const calls = all("CallExpression");
      const owner = page ? checkPage(calls) : checkHook(calls);
      for (const c of calls) {
        if (key(c.callee) === "addEventListener" && value(c.callee.object) === "viewport") {
          handler(c.arguments[1], "event");
        }
      }
      checkOperations(owner);
    }
    const types = ["FunctionDeclaration", "VariableDeclarator", "ImportSpecifier", "JSXOpeningElement",
      "ReturnStatement", "CallExpression", "NewExpression", "Property", "AssignmentExpression", "MemberExpression"];
    return {
      ...Object.fromEntries(types.map(type => {
        nodes.set(type, []);
        return [type, node => { nodes.get(type).push(node); }];
      })),
      "Program:exit": check,
    };
  },
};

export default tseslint.config(
  {
    files: ["src/features/threads/ThreadsPage.tsx", "src/features/threads/useTranscriptPosition.ts"],
    plugins: { transcript: { rules: { position: transcriptPosition } } },
    rules: { "transcript/position": "error" },
  },
  {
    files: ["public/thread-viewer-v1.html"],
    // The fixed receiver is one inline script. Preserve source coordinates.
    processor: {
      preprocess(html) {
        const script = html.match(/<script>([\s\S]*?)<\/script>/i);
        if (!script) throw new Error("Expected the Thread viewer's inline script");
        const prefix = html.slice(0, script.index + "<script>".length);
        return [prefix.replace(/[^\n]/g, " ") + script[1]];
      },
      postprocess: ([messages]) => messages,
    },
    rules: {
      "no-restricted-syntax": [
        "error",
        ...["Width", "Height"].map(axis => ({
          selector: "CallExpression[arguments.0.value='scroll'] " +
            "CallExpression[callee.property.name='min'] > BinaryExpression[operator='-']" +
            `[left.property.name='scroll${axis}'][right.property.name='client${axis}']`,
          message: "The viewer marker can inflate this scroll limit. Use the actual scroll offset and convert the viewport edge to local coordinates.",
        })),
      ],
    },
  },
  {
    files: ["src/**/*.{ts,tsx}", "connection/src/**/*.ts"],
    plugins: { 'owned-copy': ownedCopyPlugin },
    rules: { 'owned-copy/no-untranslated-copy': 'error' },
  },
  {
    ignores: [
      "dist",
      "dist-connection",
      "node_modules",
      "scripts/**",
      "vite.config.ts",
      "**/*.config.js",
      "**/*.config.ts",
    ],
    // The v3 plugin cannot discover a config through Tailwind v4's package
    // exports. Keep one shared empty compatibility config so each linted file
    // reuses the plugin cache instead of rebuilding its v3 model from scratch.
    settings: {
      tailwindcss: {
        config: {},
        // Preserve the plugin defaults and add the repository's shadcn helper.
        // v3 inspects named call expressions in both .ts and .tsx files.
        callees: ["classnames", "clsx", "ctl", "cva", "tv", "cn"],
      },
    },
  },

  // Base TS + React (non-type-checked — the `tsc --noEmit` step covers full
  // type checking; running typescript-eslint's type-aware rules under
  // project=tsconfig.json doubles the wall-clock and adds zero unique
  // findings on this codebase).
  {
    files: ["src/**/*.{ts,tsx}", "connection/src/**/*.ts"],
    extends: [
      ...tseslint.configs.recommended,
      react.configs.flat.recommended,
      react.configs.flat["jsx-runtime"],
    ],
    plugins: {
      "react-hooks": reactHooks,
    },
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      parserOptions: {
        ecmaFeatures: { jsx: true },
      },
    },
    settings: {
      react: { version: "detect" },
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "@typescript-eslint/no-explicit-any": "error",
      // Blocks `style` on both DOM nodes and component props — the design
      // system's single inline-style escape hatch is "don't".
      "react/forbid-component-props": ["error", { forbid: ["style"] }],
      "react/forbid-dom-props": ["error", { forbid: ["style"] }],
      // Existing files use legacy fragment / unescaped apostrophe patterns
      // we don't want to churn in this PR.
      "react/no-unescaped-entities": "off",
      // TypeScript supplies prop validation; prop-types is a JS-era check.
      "react/prop-types": "off",
      // The remaining `any`s in callbacks are typed unknown elsewhere; the
      // typecheck step catches genuine type holes.
      "@typescript-eslint/no-unused-vars": [
        "error",
        { argsIgnorePattern: "^_", varsIgnorePattern: "^_" },
      ],
    },
  },

  // Cross-feature import boundary — features may only import sanctioned roots.
  // Prototypes are deliberately exempt: their whole purpose is to re-render a
  // feature's composition against mock data (see PR 3 — `prototypes/threads-v2`
  // imports `ThreadsPage` to prove the harness keeps the page as the single
  // source of truth).
  {
    files: ["src/features/**/*.{ts,tsx}"],
    plugins: {
      "feature-boundaries": featureBoundariesPlugin,
    },
    rules: {
      "feature-boundaries/no-cross-feature-imports": "error",
      "no-restricted-imports": ["error", {
        patterns: [
          {
            group: ["@/features/*/*", "@/features/*/**"],
            message: "Cross-feature imports are forbidden. Share through @/design-system/ or @/hooks/.",
          },
          {
            group: ["@/components", "@/components/*"],
            message: "@/components is deleted. Use @/design-system/primitives or /patterns.",
          },
          {
            // Deep imports into lib/api modules are forbidden; the bare
            // module `@/lib/api` (re-exporting `ApiError`) and the pure-types
            // module `@/lib/api/types` stay allowed.
            group: ["@/lib/api/*", "!@/lib/api/types"],
            message: "Compositions must use hooks from @/hooks/, not call lib/api directly.",
          },
        ],
      }],
    },
  },

  // Primitives may not import patterns/layouts/hooks/lib.
  {
    files: ["src/design-system/primitives/**/*.{ts,tsx}"],
    rules: {
      "no-restricted-imports": ["error", {
        patterns: [
          { group: ["@/design-system/patterns/*"], message: "primitives may not import patterns" },
          { group: ["@/design-system/layouts/*"], message: "primitives may not import layouts" },
          { group: ["@/hooks/*"], message: "primitives are pure UI" },
          // The `cn` helper at `@/lib/utils` is allowed; ban everything else
          // under @/lib via a narrow pattern instead of a wildcard group.
          { group: ["@/lib/api", "@/lib/api/*", "@/lib/auth", "@/lib/orgSlug"], message: "primitives are pure UI — no data/auth deps" },
        ],
      }],
    },
  },

  // Patterns compose primitives (and sibling patterns) into props-in/JSX-out
  // composites. They may NOT reach up the layer stack (layouts, hooks,
  // features) or pull data/auth directly — those arrive as props. This is the
  // mechanical backstop for the layer-violation REVISE class: a pre-push
  // checklist runs once, but eslint runs on every push, including revises
  // (TaskCard -> useTasksRoutes slipped the checklist and was only caught at
  // REVISE r3).
  //
  // `allowTypeImports: true` on the lib group is load-bearing: patterns keep
  // their compile-erased `import type … from '@/lib/api/types'|'@/lib/api/agents'`
  // (8 patterns rely on these) while runtime VALUE imports from the same group
  // are still caught. Sibling-pattern composition (`@/design-system/patterns/*`)
  // is deliberately NOT banned — e.g. RecipientsInput imports MentionAutocomplete.
  {
    files: ["src/design-system/patterns/**/*.{ts,tsx}"],
    rules: {
      "no-restricted-imports": ["error", {
        patterns: [
          { group: ["@/design-system/layouts/*"], message: "patterns may not import layouts" },
          { group: ["@/hooks/*"], message: "patterns are pure props-in/JSX-out — no hooks (data arrives as props)" },
          { group: ["@/features/*", "@/features/*/**"], message: "patterns may not reach up into features" },
          { group: ["@/lib/api", "@/lib/api/*", "@/lib/auth", "@/lib/orgSlug"], message: "patterns take data/auth via props, not direct imports", allowTypeImports: true },
        ],
      }],
    },
  },

  // Tailwind class hygiene (scoped — see header comment for why primitives
  // get a pass on no-arbitrary-value).
  //
  // eslint-plugin-tailwindcss v3's class-order resolver hangs against our
  // Tailwind v4 CSS-first setup, which intentionally has no v3-style config.
  // Keep the correctness rules below; disable only the incompatible ordering
  // rule until the plugin supports this setup.
  {
    files: ["src/**/*.{ts,tsx}", "connection/src/**/*.ts"],
    plugins: { tailwindcss: tailwind },
    rules: {
      "tailwindcss/no-contradicting-classname": "error",
      "tailwindcss/classnames-order": "off",
      // no-custom-classname is overly aggressive against our token-aliased
      // utilities (text-h1, text-overline, bg-surface-sunken etc.); the
      // hex-code grep in scripts/verify-design-system.sh is the real
      // safety rail.
      "tailwindcss/no-custom-classname": "off",
    },
  },

  // Strict no-arbitrary-value for the feature surface only. The
  // design-system tree is exempt:
  //   - primitives wrap upstream shadcn templates whose canonical class
  //     lists include arbitrary values (min-w-[8rem] on Radix popovers,
  //     bg-black/60 on dialog scrims).
  //   - patterns implement DESIGN.md component tokens that occasionally
  //     map to arbitrary values (KbdChip's inset box-shadow per the
  //     `components.kbd_chip.box_shadow` spec).
  // Features compose patterns and therefore should NEVER need to reach
  // for arbitrary values — that's where the rule earns its keep.
  {
    files: ["src/features/**/*.{ts,tsx}"],
    plugins: { tailwindcss: tailwind },
    rules: {
      "tailwindcss/no-arbitrary-value": "error",
    },
  },
);
