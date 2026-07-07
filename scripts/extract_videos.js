(() => {
    const videos = [];
    const links = document.querySelectorAll('a[href*="/video/BV"]');
    const seen = new Set();
    links.forEach(link => {
        const href = link.getAttribute('href');
        const m = href.match(/\/video\/(BV[a-zA-Z0-9]+)/);
        if (!m || seen.has(m[1])) return;
        seen.add(m[1]);
        const container = link.closest('li') || link.parentElement;
        videos.push({
            bvid: m[1],
            text: (container || link).textContent.replace(/\s+/g, ' ').trim().substring(0, 250)
        });
    });
    return JSON.stringify({count: videos.length, videos: videos});
})();
