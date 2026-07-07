(() => {
    const videos = [];
    const links = document.querySelectorAll('a[href*="/video/BV"]');
    const seen = new Set();
    links.forEach(link => {
        const href = link.getAttribute('href');
        const m = href.match(/\/video\/(BV[a-zA-Z0-9]+)/);
        if (!m || seen.has(m[1])) return;
        seen.add(m[1]);
        const li = link.closest('li') || link.parentElement;
        const text = (li || link).textContent.replace(/\s+/g, ' ').trim();
        videos.push({bvid: m[1], text: text.substring(0, 300)});
    });
    return JSON.stringify({count: videos.length, videos: videos});
})();
