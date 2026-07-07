(() => {
    const videos = [];
    const links = document.querySelectorAll('a[href*="/video/BV"]');
    const seen = new Set();
    
    links.forEach(link => {
        const href = link.getAttribute('href');
        const m = href.match(/\/video\/(BV[a-zA-Z0-9]+)/);
        if (!m || seen.has(m[1])) return;
        seen.add(m[1]);
        
        // Find the closest list item container
        const container = link.closest('li') || link.parentElement;
        
        // Get ALL text content (longer limit)
        const fullText = (container || link).textContent.replace(/\s+/g, ' ').trim();
        
        // Try to find specific elements within the container
        const titleEl = container ? container.querySelector('[title], .title, h3, h4, a[title]') : null;
        const title = titleEl ? titleEl.getAttribute('title') || titleEl.textContent.trim() : '';
        
        videos.push({
            bvid: m[1],
            title: title.substring(0, 150),
            fullText: fullText.substring(0, 400),
            href: href
        });
    });
    return JSON.stringify({count: videos.length, videos: videos});
})();
