function FindProxyForURL(url, host) {
  var proxy = "PROXY __PROXY_HOST__:__PROXY_PORT__";
  // The quoted token is deliberately valid PAC syntax even when an older
  // already-running proxy has not learned to substitute it yet.
  var proxyAssets = "__PROXY_ASSETS__" === "true";
  var gatewayPatterns = [
    "route-*.maj-soul.com",
    "route-*.majsoul.com",
    "route-*.mahjongsoul.com",
    "gateway*.maj-soul.com",
    "gateway*.majsoul.com",
    "gateway*.mahjongsoul.com",
    "lb-*.maj-soul.com",
    "lb-*.majsoul.com",
    "lb-*.mahjongsoul.com"
  ];
  var assetDomains = [
    "maj-soul.com",
    "majsoul.com",
    "mahjongsoul.com",
    "catmjstudio.com"
  ];

  host = host.toLowerCase();
  for (var gatewayIndex = 0; gatewayIndex < gatewayPatterns.length; gatewayIndex++) {
    if (shExpMatch(host, gatewayPatterns[gatewayIndex])) {
      return proxy;
    }
  }

  // AssetBundles do not contain the Liqi messages modified by `mod`. Keeping
  // them on the official CDN avoids relaying hundreds of large files through
  // Python. Full-domain interception remains available when `replace` is on.
  if (proxyAssets) {
    for (var assetIndex = 0; assetIndex < assetDomains.length; assetIndex++) {
      var domain = assetDomains[assetIndex];
      if (host === domain || dnsDomainIs(host, "." + domain)) {
        return proxy;
      }
    }
  }
  return "DIRECT";
}
