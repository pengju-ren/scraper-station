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
        
        let remaining = text;
        const isNew = remaining.includes('最新');
        const isCharging = remaining.includes('充电专属');
        remaining = remaining.replace('最新', '').replace('充电专属', '').replace('稍后再看', '|||').trim();
        
        const parts = remaining.split('|||');
        const metaPart = parts[0] || '';
        const infoPart = parts[1] || '';
        
        let duration = '', play = 0, danmaku = 0;
        const durMatch = metaPart.match(/(\d{1,2}:\d{2}(?::\d{2})?)/);
        if (durMatch) {
            duration = durMatch[1];
            const nums = metaPart.substring(0, metaPart.indexOf(duration)).trim().split(/\s+/).filter(n => /^\d+$/.test(n)).map(Number);
            if (nums.length >= 2) { play = nums[nums.length-2]; danmaku = nums[nums.length-1]; }
            else if (nums.length === 1) play = nums[0];
        }
        
        let title = infoPart.replace(/\d+小时前(\s*编辑)?$/, '').replace(/\d+分钟前$/, '').replace(/\d+天前$/, '').replace(/\d{2}-\d{2}$/, '').trim();
        let dateStr = '';
        const dm = infoPart.match(/(\d{2}-\d{2})/);
        if (dm) dateStr = dm[1];
        else {
            const rm = infoPart.match(/(\d+小时前|\d+分钟前|\d+天前)/);
            if (rm) dateStr = rm[1];
        }
        
        videos.push({
            bvid, title, duration, play, danmaku,
            isNew, isCharging, dateRelative: dateStr,
        });
    });
    
    return JSON.stringify({count: videos.length, videos: videos});
})();
