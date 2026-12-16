// SSR-only test shim: Next.js loads CSS imports, while the Node test runner does not.
require.extensions[".css"] = () => undefined;
