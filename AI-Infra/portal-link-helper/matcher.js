(() => {
    'use strict';

    const loginRoute = /(?:^|\/)(?:log[-_]?in|sign[-_]?in|logout|signout|oauth2?|sso|authenticate|登录|登出)(?:[./;]|$)/i;
    const claimPath = /(?:^|\/)(?:(?:claim|receive|accept|acquire|pickup)(?:[-_]?(?:task|packet|package|job))?|(?:task|packet|package|job)[-_]?(?:claim|receive|accept)|领取|认领|接单)(?:[./;]|$)/i;
    const actionText = /登录|登出|退出|领取|认领|接单|抢单|(?:\blog\s*(?:in|out)|\bsign\s*(?:in|out)|\bclaim|\baccept|\breceive)\b/i;
    const navText = /下载(?:中心|页面|列表|记录|管理|帮助)|导出(?:中心|页面|列表|记录|管理)|(?:download|export)\s+(?:page|history|center|manager)/i;
    const assetPath = /\.(?:zip|7z|rar|tar(?:\.(?:gz|xz|bz2|zst))?|tgz|gz|bz2|xz|zst|pcd|las|laz|mcap|bag)$/i;
    const downloadAction = /(?:^|\/)(?:(?:download|export)(?:[-_]?(?:file|archive|packet|package|dataset|result))?|(?:file|packet|package)[-_]?download)(?:[./;]|$)/i;

    function readable(value) {
        try { return decodeURIComponent(value); } catch { return value; }
    }

    function routeKey(locationHref) {
        let current;
        try { current = new URL(locationHref); } catch { return ''; }
        if (!/^https?:$/.test(current.protocol) || current.username || current.password) return '';
        const path = current.pathname.replace(/\/+$/, '');
        const hash = current.hash.match(/^#!?(\/[^?#]*)/);
        const fragment = hash ? hash[1].replace(/\/+$/, '') : '';
        if (loginRoute.test(readable(path)) || loginRoute.test(readable(fragment))) return '';
        if (hash) return fragment ? path + '#' + fragment : '';
        if (!path || /^\/index\.html?$/i.test(path)) return '';
        return path;
    }

    function matchLink({ href, text = '', download = false, baseUrl } = {}) {
        if (typeof href !== 'string' || !href.trim() || href.trim().startsWith('#')) return '';
        let base, target;
        try { base = new URL(baseUrl); target = new URL(href, base); } catch { return ''; }
        if (!/^https?:$/.test(base.protocol) || !/^https?:$/.test(target.protocol) || target.username || target.password) return '';
        if (base.origin + base.pathname + base.search === target.origin + target.pathname + target.search) return '';
        if (target.pathname === '/' && !target.search) return '';
        if (/^#!?\//.test(target.hash)) return '';
        const label = String(text).trim();
        const path = readable(target.pathname);
        if (loginRoute.test(path) || claimPath.test(path) || actionText.test(label) || navText.test(label)) return '';
        const action = ['action', 'op', 'method', 'do'].map(key => target.searchParams.get(key) || '').join(' ');
        if (/(?:claim|receive|accept|pickup|login|sign[-_]?in|领取|认领|登录)/i.test(action)) return '';
        const attachment = /^attachment(?:\s*;|$)/i.test(target.searchParams.get('response-content-disposition') || '');
        const directText = /下载|导出|\b(?:download|export)\b/i.test(label);
        return download === true || directText || assetPath.test(path) || downloadAction.test(path) || attachment ? target.href : '';
    }

    const api = Object.freeze({ routeKey, matchLink });
    globalThis.SgmDownloadLinks = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
