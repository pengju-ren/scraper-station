(() => {
    const videos = [];
    const cards = document.querySelectorAll('.bili-video-card');
    cards.forEach(card => {
        const wrap = card.querySelector('.bili-video-card__wrap');
        if (!wrap) return;
        
        const text = wrap.textContent.replace(/[\uD800-\uDFFF]/g, '').trim();
        const link = card.querySelector('a[href*="/video/BV"]');
        const href = link ? link.getAttribute('href') : '';
        const bvMatch = href.match(/\/video\/(BV[a-zA-Z0-9]+)/);
        const bvid = bvMatch ? bvMatch[1] : '';
        if (!bvid) return;
        
        // Extract from alt text for title
        const img = card.querySelector('img[alt]');
        const title = img ? img.getAttribute('alt') : '';
        
        // Parse numbers from text
        let remaining = text.replace('稍后再看', '|||');
        const parts = remaining.split('|||');
        const metaPart = parts[0] || '';
        const infoPart = parts[1] || '';
        
        // Duration
        let duration = '';
        const durMatch = metaPart.match(/(\d{1,2}:\d{2}:\d{2}|\d{1,2}:\d{2})/);
        if (durMatch) duration = durMatch[1];
        
        // Play count
        const playMatch = metaPart.match(/(\d+\.?\d*万|\d+)/);
        let play = playMatch ? playMatch[1] : '';
        
        // Date - look for YYYY-MM-DD or MM-DD
        let dateStr = '';
        const fullDate = infoPart.match(/(\d{4}-\d{2}-\d{2})/);
        if (fullDate) dateStr = fullDate[1];
        else {
            const shortDate = infoPart.match(/(\d{2}-\d{2})$/);
            if (shortDate) dateStr = shortDate[1];
        }
        
        videos.push({
            bvid, title, duration, play,
            date: dateStr,
            raw: text.substring(0, 300),
        });
    });
    return JSON.stringify({count: videos.length, videos: videos});
})();
