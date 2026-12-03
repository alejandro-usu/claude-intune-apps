// Serves the website (site/build.py's _site/, uploaded with the Worker) at
// alejandro-usu.dev/intune-apps/. The path from before the repo was renamed, /claude-intune-apps/,
// redirects to the same page there.
const PREFIX = "/intune-apps";
const OLD_PREFIX = "/claude-intune-apps";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === OLD_PREFIX || url.pathname.startsWith(OLD_PREFIX + "/")) {
      const rest = url.pathname.slice(OLD_PREFIX.length) || "/";
      return Response.redirect(url.origin + PREFIX + rest + url.search, 301);
    }
    if (url.pathname === PREFIX) {
      return Response.redirect(url.origin + PREFIX + "/" + url.search, 301);
    }
    if (url.pathname.startsWith(PREFIX + "/")) {
      url.pathname = url.pathname.slice(PREFIX.length) || "/";
      return env.ASSETS.fetch(new Request(url, request));
    }
    return new Response("Not Found", { status: 404 });
  },
};
