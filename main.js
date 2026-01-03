// 学术论文动态分析平台 - 主要JavaScript逻辑

// 模拟数据
const mockData = {
    // 系统状态数据
    systemStatus: {
        papersToday: 127,
        lastUpdate: '2025-11-22 14:30',
        totalPapers: 15420,
        activeTopics: 15,
        systemHealth: 'healthy'
    },

    // 主题数据
    themes: [
        { id: 1, name: '大模型推理优化', count: 234, trend: 'up', growth: '+12%', color: '#00d4ff', icon: '🧠', description: '专注于大型语言模型推理效率优化的研究' },
        { id: 2, name: '多模态对齐', count: 189, trend: 'up', growth: '+8%', color: '#4a90a4', icon: '👁️', description: '文本、图像、音频等多模态数据的融合与对齐' },
        { id: 3, name: 'Transformer架构', count: 312, trend: 'stable', growth: '+3%', color: '#7dcfb6', icon: '⚡', description: 'Transformer模型架构的创新和改进' },
        { id: 4, name: '神经网络压缩', count: 156, trend: 'up', growth: '+15%', color: '#b8e6b8', icon: '🗜️', description: '神经网络模型压缩和量化技术' },
        { id: 5, name: '联邦学习', count: 98, trend: 'up', growth: '+22%', color: '#ff6b35', icon: '🤝', description: '分布式隐私保护机器学习' },
        { id: 6, name: '图神经网络', count: 167, trend: 'stable', growth: '+5%', color: '#f7931e', icon: '🔺', description: '图结构数据的深度学习模型' },
        { id: 7, name: '强化学习', count: 203, trend: 'up', growth: '+18%', color: '#c5d86d', icon: '🎯', description: '智能体与环境交互的学习算法' },
        { id: 8, name: '计算机视觉', count: 278, trend: 'up', growth: '+7%', color: '#a8dadc', icon: '👁️', description: '图像识别和理解技术' },
        { id: 9, name: '自然语言处理', count: 345, trend: 'up', growth: '+11%', color: '#457b9d', icon: '💬', description: '文本理解和生成技术' },
        { id: 10, name: '生成对抗网络', count: 134, trend: 'down', growth: '-3%', color: '#1d3557', icon: '🎭', description: '生成模型和对抗训练' }
    ],

    // 月度趋势数据
    monthlyTrends: {
        months: ['6月', '7月', '8月', '9月', '10月', '11月'],
        papers: [1200, 1350, 1180, 1420, 1380, 1650],
        themes: {
            '大模型推理优化': [45, 52, 48, 61, 58, 67],
            '多模态对齐': [32, 38, 35, 42, 39, 45],
            'Transformer架构': [58, 65, 62, 71, 68, 75]
        }
    },

    // 关键词热度数据
    keywordTrends: [
        { name: 'LLM', value: 892, trend: 'up' },
        { name: 'Transformer', value: 756, trend: 'up' },
        { name: 'Attention', value: 634, trend: 'stable' },
        { name: 'BERT', value: 523, trend: 'down' },
        { name: 'GPT', value: 891, trend: 'up' },
        { name: 'Diffusion', value: 445, trend: 'up' },
        { name: 'CLIP', value: 367, trend: 'up' },
        { name: 'ViT', value: 298, trend: 'stable' },
        { name: 'LoRA', value: 234, trend: 'up' },
        { name: 'QLoRA', value: 189, trend: 'up' },
        { name: 'RAG', value: 312, trend: 'up' },
        { name: 'Fine-tuning', value: 456, trend: 'stable' },
        { name: 'Zero-shot', value: 278, trend: 'up' },
        { name: 'Few-shot', value: 245, trend: 'stable' },
        { name: 'Multimodal', value: 567, trend: 'up' }
    ],

    // 核心发现数据
    keyFindings: [
        {
            title: '大模型推理优化成为最热研究方向',
            description: '本月共收录234篇相关论文，增长12%，主要集中在量化、剪枝和知识蒸馏技术',
            impact: 'high',
            trend: 'up',
            theme: '大模型推理优化'
        },
        {
            title: '多模态对齐技术快速发展',
            description: 'CLIP和BLIP模型变体大量涌现，视觉-语言任务性能显著提升',
            impact: 'medium',
            trend: 'up',
            theme: '多模态对齐'
        },
        {
            title: '联邦学习在隐私保护方面取得突破',
            description: '新算法在保护用户隐私的同时，模型精度提升15%，受到工业界关注',
            impact: 'high',
            trend: 'up',
            theme: '联邦学习'
        },
        {
            title: 'Transformer架构创新趋于稳定',
            description: '相比去年的爆发式增长，今年Transformer相关研究更专注于应用和优化',
            impact: 'medium',
            trend: 'stable',
            theme: 'Transformer架构'
        }
    ],

    // 论文数据
    papers: [
        {
            id: 1,
            title: 'Efficient Inference of Large Language Models via Attention Pruning',
            authors: ['Zhang Wei', 'Li Ming', 'Chen Jie'],
            year: 2025,
            theme: '大模型推理优化',
            abstract: '本文提出了一种新颖的注意力剪枝方法，能够在保持模型性能的同时显著减少推理计算量...',
            keywords: ['LLM', 'Attention', 'Pruning', 'Efficiency'],
            citations: 45,
            pdfUrl: '#',
            publishDate: '2025-11-20'
        },
        {
            id: 2,
            title: 'Multimodal Alignment via Cross-Modal Contrastive Learning',
            authors: ['Wang Xiaoyu', 'Liu Yang', 'Zhao Hong'],
            year: 2025,
            theme: '多模态对齐',
            abstract: '我们提出了一种跨模态对比学习方法，有效提升了文本-图像对齐的性能...',
            keywords: ['Multimodal', 'Contrastive Learning', 'Alignment'],
            citations: 32,
            pdfUrl: '#',
            publishDate: '2025-11-19'
        },
        {
            id: 3,
            title: 'Federated Learning with Differential Privacy Guarantees',
            authors: ['Smith John', 'Brown Anna', 'Davis Robert'],
            year: 2025,
            theme: '联邦学习',
            abstract: '在联邦学习框架下实现了更强的差分隐私保护，同时保持了较高的模型精度...',
            keywords: ['Federated Learning', 'Differential Privacy', 'Security'],
            citations: 28,
            pdfUrl: '#',
            publishDate: '2025-11-18'
        }
    ]
};

// 工具函数
const utils = {
    // 格式化数字
    formatNumber(num) {
        return num.toLocaleString();
    },

    // 获取趋势图标
    getTrendIcon(trend) {
        const icons = {
            up: '📈',
            down: '📉',
            stable: '➡️'
        };
        return icons[trend] || '➡️';
    },

    // 获取影响力颜色
    getImpactColor(impact) {
        const colors = {
            high: '#ff6b35',
            medium: '#f7931e',
            low: '#c5d86d'
        };
        return colors[impact] || '#c5d86d';
    },

    // 动画滚动到元素
    scrollToElement(elementId) {
        const element = document.getElementById(elementId);
        if (element) {
            element.scrollIntoView({ behavior: 'smooth' });
        }
    },

    // 显示通知
    showNotification(message, type = 'info') {
        const notification = document.createElement('div');
        notification.className = `fixed top-4 right-4 p-4 rounded-lg text-white z-50 transition-all duration-300 ${
            type === 'success' ? 'bg-green-500' : 
            type === 'error' ? 'bg-red-500' : 
            type === 'warning' ? 'bg-yellow-500' : 'bg-blue-500'
        }`;
        notification.textContent = message;
        document.body.appendChild(notification);
        
        setTimeout(() => {
            notification.style.opacity = '0';
            setTimeout(() => notification.remove(), 300);
        }, 3000);
    }
};

// 图表配置
const chartConfigs = {
    // 主题分布饼图
    createThemePieChart(containerId) {
        const chart = echarts.init(document.getElementById(containerId));
        const data = mockData.themes.slice(0, 8).map(theme => ({
            name: theme.name,
            value: theme.count,
            itemStyle: { color: theme.color }
        }));

        const option = {
            backgroundColor: 'transparent',
            tooltip: {
                trigger: 'item',
                backgroundColor: 'rgba(0, 0, 0, 0.8)',
                borderColor: '#00d4ff',
                textStyle: { color: '#fff' }
            },
            legend: {
                orient: 'vertical',
                left: 'left',
                textStyle: { color: '#fff' }
            },
            series: [{
                name: '论文数量',
                type: 'pie',
                radius: ['40%', '70%'],
                center: ['60%', '50%'],
                avoidLabelOverlap: false,
                label: {
                    show: false,
                    position: 'center'
                },
                emphasis: {
                    label: {
                        show: true,
                        fontSize: '18',
                        fontWeight: 'bold',
                        color: '#fff'
                    }
                },
                labelLine: {
                    show: false
                },
                data: data
            }]
        };

        chart.setOption(option);
        return chart;
    },

    // 月度趋势折线图
    createTrendLineChart(containerId) {
        const chart = echarts.init(document.getElementById(containerId));
        const { months, papers } = mockData.monthlyTrends;

        const option = {
            backgroundColor: 'transparent',
            tooltip: {
                trigger: 'axis',
                backgroundColor: 'rgba(0, 0, 0, 0.8)',
                borderColor: '#00d4ff',
                textStyle: { color: '#fff' }
            },
            grid: {
                left: '3%',
                right: '4%',
                bottom: '3%',
                containLabel: true
            },
            xAxis: {
                type: 'category',
                boundaryGap: false,
                data: months,
                axisLine: { lineStyle: { color: '#4a90a4' } },
                axisLabel: { color: '#fff' }
            },
            yAxis: {
                type: 'value',
                axisLine: { lineStyle: { color: '#4a90a4' } },
                axisLabel: { color: '#fff' },
                splitLine: { lineStyle: { color: 'rgba(74, 144, 164, 0.2)' } }
            },
            series: [{
                name: '论文数量',
                type: 'line',
                smooth: true,
                data: papers,
                lineStyle: { color: '#00d4ff', width: 3 },
                areaStyle: {
                    color: {
                        type: 'linear',
                        x: 0, y: 0, x2: 0, y2: 1,
                        colorStops: [
                            { offset: 0, color: 'rgba(0, 212, 255, 0.3)' },
                            { offset: 1, color: 'rgba(0, 212, 255, 0.05)' }
                        ]
                    }
                },
                itemStyle: { color: '#00d4ff' }
            }]
        };

        chart.setOption(option);
        return chart;
    },

    // 关键词词云图
    createKeywordCloudChart(containerId) {
        const chart = echarts.init(document.getElementById(containerId));
        const data = mockData.keywordTrends.map(item => ({
            name: item.name,
            value: item.value,
            textStyle: {
                color: item.trend === 'up' ? '#00d4ff' : 
                       item.trend === 'down' ? '#ff6b35' : '#4a90a4'
            }
        }));

        const option = {
            backgroundColor: 'transparent',
            tooltip: {
                show: true,
                backgroundColor: 'rgba(0, 0, 0, 0.8)',
                borderColor: '#00d4ff',
                textStyle: { color: '#fff' }
            },
            series: [{
                type: 'wordCloud',
                shape: 'circle',
                left: 'center',
                top: 'center',
                width: '80%',
                height: '80%',
                sizeRange: [12, 40],
                rotationRange: [-45, 45],
                rotationStep: 15,
                gridSize: 8,
                drawOutOfBound: false,
                textStyle: {
                    fontFamily: 'Inter, sans-serif',
                    fontWeight: 'bold',
                    color: function () {
                        return `rgb(${Math.round(Math.random() * 100 + 155)}, ${Math.round(Math.random() * 100 + 155)}, 255)`;
                    }
                },
                emphasis: {
                    textStyle: {
                        shadowBlur: 10,
                        shadowColor: '#00d4ff'
                    }
                },
                data: data
            }]
        };

        chart.setOption(option);
        return chart;
    }
};

// 页面初始化
const pageInit = {
    // 初始化首页
    initDashboard() {
        // 更新系统状态
        this.updateSystemStatus();
        
        // 初始化图表
        setTimeout(() => {
            chartConfigs.createThemePieChart('theme-pie-chart');
            chartConfigs.createTrendLineChart('trend-line-chart');
            chartConfigs.createKeywordCloudChart('keyword-cloud-chart');
        }, 100);

        // 初始化动画
        this.initAnimations();
        
        // 初始化滚动动画
        this.initScrollAnimations();
        
        // 初始化粒子效果
        this.initParticleEffect();
    },

    // 更新系统状态显示
    updateSystemStatus() {
        const status = mockData.systemStatus;
        
        // 更新数字显示
        // 注意：papers-today 和 last-update 由 crawlerUtils 控制，不再使用 mock 数据
        const elements = {
            // 'papers-today': status.papersToday,  // 已移除，由 crawlerUtils 控制
            // 'last-update': status.lastUpdate,    // 已移除，由 crawlerUtils 控制
            'total-papers': utils.formatNumber(status.totalPapers),
            'active-topics': status.activeTopics
        };

        Object.entries(elements).forEach(([id, value]) => {
            const element = document.getElementById(id);
            if (element) {
                if (id === 'last-update') {
                    element.textContent = value;
                } else {
                    this.animateNumber(element, value);
                }
            }
        });
    },

    // 数字滚动动画
    animateNumber(element, targetValue) {
        const isNumber = !isNaN(targetValue);
        if (!isNumber) {
            element.textContent = targetValue;
            return;
        }

        const startValue = 0;
        const duration = 2000;
        const startTime = performance.now();

        const animate = (currentTime) => {
            const elapsed = currentTime - startTime;
            const progress = Math.min(elapsed / duration, 1);
            
            // 使用缓动函数
            const easeOutQuart = 1 - Math.pow(1 - progress, 4);
            const currentValue = Math.floor(startValue + (targetValue - startValue) * easeOutQuart);
            element.textContent = utils.formatNumber(currentValue);

            if (progress < 1) {
                requestAnimationFrame(animate);
            }
        };

        requestAnimationFrame(animate);
    },

    // 初始化动画效果
    initAnimations() {
        // 页面加载动画
        anime({
            targets: '.fade-in-up',
            translateY: [50, 0],
            opacity: [0, 1],
            duration: 800,
            delay: anime.stagger(100),
            easing: 'easeOutQuart'
        });

        // 卡片悬停效果
        document.querySelectorAll('.hover-card').forEach(card => {
            card.addEventListener('mouseenter', () => {
                anime({
                    targets: card,
                    translateY: -8,
                    scale: 1.02,
                    boxShadow: '0 20px 40px rgba(0, 212, 255, 0.2)',
                    duration: 300,
                    easing: 'easeOutQuart'
                });
            });

            card.addEventListener('mouseleave', () => {
                anime({
                    targets: card,
                    translateY: 0,
                    scale: 1,
                    boxShadow: '0 10px 20px rgba(0, 0, 0, 0.1)',
                    duration: 300,
                    easing: 'easeOutQuart'
                });
            });
        });

        // 脉冲动画
        anime({
            targets: '.pulse-dot',
            scale: [1, 1.2, 1],
            duration: 2000,
            loop: true,
            easing: 'easeInOutSine'
        });

        // 图表动画
        anime({
            targets: '.chart-container',
            opacity: [0, 1],
            scale: [0.9, 1],
            duration: 1000,
            delay: 500,
            easing: 'easeOutQuart'
        });

        // 标题动画
        anime({
            targets: 'h1, h2',
            opacity: [0, 1],
            translateX: [-30, 0],
            duration: 800,
            delay: anime.stagger(200),
            easing: 'easeOutQuart'
        });
    },

    // 初始化滚动动画
    initScrollAnimations() {
        const observerOptions = {
            threshold: 0.1,
            rootMargin: '0px 0px -50px 0px'
        };

        const observer = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    anime({
                        targets: entry.target,
                        opacity: [0, 1],
                        translateY: [30, 0],
                        duration: 600,
                        easing: 'easeOutQuart'
                    });
                    observer.unobserve(entry.target);
                }
            });
        }, observerOptions);

        // 观察所有需要动画的元素
        document.querySelectorAll('.fade-in-up, .hover-card, .glass-card').forEach(el => {
            observer.observe(el);
        });
    },

    // 初始化粒子效果
    initParticleEffect() {
        // 创建粒子背景效果
        const canvas = document.createElement('canvas');
        canvas.style.position = 'fixed';
        canvas.style.top = '0';
        canvas.style.left = '0';
        canvas.style.width = '100%';
        canvas.style.height = '100%';
        canvas.style.pointerEvents = 'none';
        canvas.style.zIndex = '-1';
        canvas.style.opacity = '0.3';
        
        document.body.appendChild(canvas);

        const ctx = canvas.getContext('2d');
        let particles = [];

        function resizeCanvas() {
            canvas.width = window.innerWidth;
            canvas.height = window.innerHeight;
        }

        function createParticle() {
            return {
                x: Math.random() * canvas.width,
                y: Math.random() * canvas.height,
                vx: (Math.random() - 0.5) * 0.5,
                vy: (Math.random() - 0.5) * 0.5,
                size: Math.random() * 2 + 1,
                opacity: Math.random() * 0.5 + 0.2
            };
        }

        function initParticles() {
            particles = [];
            for (let i = 0; i < 50; i++) {
                particles.push(createParticle());
            }
        }

        function updateParticles() {
            particles.forEach(particle => {
                particle.x += particle.vx;
                particle.y += particle.vy;

                // 边界检查
                if (particle.x < 0 || particle.x > canvas.width) particle.vx *= -1;
                if (particle.y < 0 || particle.y > canvas.height) particle.vy *= -1;
            });
        }

        function drawParticles() {
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            
            particles.forEach(particle => {
                ctx.beginPath();
                ctx.arc(particle.x, particle.y, particle.size, 0, Math.PI * 2);
                ctx.fillStyle = `rgba(0, 212, 255, ${particle.opacity})`;
                ctx.fill();
            });

            // 绘制连接线
            particles.forEach((particle, i) => {
                particles.slice(i + 1).forEach(otherParticle => {
                    const dx = particle.x - otherParticle.x;
                    const dy = particle.y - otherParticle.y;
                    const distance = Math.sqrt(dx * dx + dy * dy);

                    if (distance < 100) {
                        ctx.beginPath();
                        ctx.moveTo(particle.x, particle.y);
                        ctx.lineTo(otherParticle.x, otherParticle.y);
                        ctx.strokeStyle = `rgba(0, 212, 255, ${0.1 * (1 - distance / 100)})`;
                        ctx.lineWidth = 1;
                        ctx.stroke();
                    }
                });
            });
        }

        function animate() {
            updateParticles();
            drawParticles();
            requestAnimationFrame(animate);
        }

        resizeCanvas();
        initParticles();
        animate();

        window.addEventListener('resize', () => {
            resizeCanvas();
            initParticles();
        });
    }
};

// 搜索功能
const searchUtils = {
    // 初始化搜索功能
    initSearch() {
        const searchInput = document.getElementById('search-input');
        const searchBtn = document.getElementById('search-btn');
        const searchResults = document.getElementById('search-results');

        if (searchInput && searchBtn) {
            searchBtn.addEventListener('click', () => this.performSearch());
            searchInput.addEventListener('keypress', (e) => {
                if (e.key === 'Enter') this.performSearch();
            });
        }
    },

    // 执行搜索
    performSearch() {
        const query = document.getElementById('search-input').value.trim();
        if (!query) {
            utils.showNotification('请输入搜索关键词', 'warning');
            return;
        }

        // 模拟搜索结果
        const results = this.filterPapers(query);
        this.displaySearchResults(results);
        
        // 跳转到搜索页面（如果不在搜索页面）
        if (!window.location.pathname.includes('search.html')) {
            window.location.href = `search.html?q=${encodeURIComponent(query)}`;
        }
    },

    // 筛选论文
    filterPapers(query) {
        const lowercaseQuery = query.toLowerCase();
        return mockData.papers.filter(paper => 
            paper.title.toLowerCase().includes(lowercaseQuery) ||
            paper.authors.some(author => author.toLowerCase().includes(lowercaseQuery)) ||
            paper.keywords.some(keyword => keyword.toLowerCase().includes(lowercaseQuery)) ||
            paper.theme.toLowerCase().includes(lowercaseQuery)
        );
    },

    // 显示搜索结果
    displaySearchResults(results) {
        const container = document.getElementById('search-results');
        if (!container) return;

        if (results.length === 0) {
            container.innerHTML = '<div class="text-center text-gray-400 py-8">未找到相关论文</div>';
            return;
        }

        const html = results.map(paper => `
            <div class="bg-gray-800 rounded-lg p-6 hover-card cursor-pointer" onclick="window.paperUtils.showPaperDetail(${paper.id})">
                <h3 class="text-xl font-bold text-white mb-2">${paper.title}</h3>
                <p class="text-gray-300 mb-2">${paper.authors.join(', ')}</p>
                <p class="text-gray-400 mb-3">${paper.abstract.substring(0, 150)}...</p>
                <div class="flex items-center justify-between">
                    <div class="flex items-center space-x-2">
                        <span class="px-3 py-1 bg-blue-600 text-white text-sm rounded-full">${paper.theme}</span>
                        <span class="text-gray-400 text-sm">${paper.year}</span>
                    </div>
                    <div class="text-gray-400 text-sm">
                        引用: ${paper.citations}
                    </div>
                </div>
            </div>
        `).join('');

        container.innerHTML = html;
    }
};

// 主题管理功能
const themeUtils = {
    // 显示主题详情
    showThemeDetail(themeId) {
        const theme = mockData.themes.find(t => t.id === themeId);
        if (!theme) return;

        // 创建模态框显示主题详情
        const modal = document.createElement('div');
        modal.className = 'fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50';
        modal.innerHTML = `
            <div class="bg-gray-800 rounded-lg p-8 max-w-4xl w-full mx-4 max-h-[90vh] overflow-y-auto">
                <div class="flex justify-between items-center mb-6">
                    <h2 class="text-2xl font-bold text-white">${theme.icon} ${theme.name}</h2>
                    <button onclick="this.closest('.fixed').remove()" class="text-gray-400 hover:text-white text-2xl">&times;</button>
                </div>
                <p class="text-gray-300 mb-6">${theme.description}</p>
                <div class="grid grid-cols-1 md:grid-cols-3 gap-6 mb-6">
                    <div class="bg-gray-700 rounded-lg p-4">
                        <div class="text-2xl font-bold text-blue-400">${theme.count}</div>
                        <div class="text-gray-400">论文数量</div>
                    </div>
                    <div class="bg-gray-700 rounded-lg p-4">
                        <div class="text-2xl font-bold text-green-400">${theme.growth}</div>
                        <div class="text-gray-400">月增长</div>
                    </div>
                    <div class="bg-gray-700 rounded-lg p-4">
                        <div class="text-2xl font-bold text-yellow-400">${utils.getTrendIcon(theme.trend)}</div>
                        <div class="text-gray-400">趋势</div>
                    </div>
                </div>
                <div class="bg-gray-700 rounded-lg p-4">
                    <h3 class="text-lg font-bold text-white mb-4">相关论文</h3>
                    <div id="theme-papers" class="space-y-3">
                        ${mockData.papers.filter(p => p.theme === theme.name).map(paper => `
                            <div class="bg-gray-600 rounded p-3">
                                <h4 class="text-white font-medium">${paper.title}</h4>
                                <p class="text-gray-400 text-sm">${paper.authors.join(', ')} - ${paper.year}</p>
                            </div>
                        `).join('')}
                    </div>
                </div>
            </div>
        `;

        document.body.appendChild(modal);
    },

    // 编辑主题
    editTheme(themeId) {
        utils.showNotification('主题编辑功能开发中...', 'info');
    }
};

// 论文管理功能
const paperUtils = {
    // 显示论文详情
    showPaperDetail(paperId) {
        const paper = mockData.papers.find(p => p.id === paperId);
        if (!paper) return;

        const modal = document.createElement('div');
        modal.className = 'fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50';
        modal.innerHTML = `
            <div class="bg-gray-800 rounded-lg p-8 max-w-4xl w-full mx-4 max-h-[90vh] overflow-y-auto">
                <div class="flex justify-between items-center mb-6">
                    <h2 class="text-2xl font-bold text-white">论文详情</h2>
                    <button onclick="this.closest('.fixed').remove()" class="text-gray-400 hover:text-white text-2xl">&times;</button>
                </div>
                <div class="space-y-4">
                    <div>
                        <h3 class="text-xl font-bold text-white mb-2">${paper.title}</h3>
                        <p class="text-gray-300">${paper.authors.join(', ')}</p>
                        <p class="text-gray-400">${paper.year} • ${paper.theme}</p>
                    </div>
                    <div>
                        <h4 class="text-lg font-bold text-white mb-2">摘要</h4>
                        <p class="text-gray-300">${paper.abstract}</p>
                    </div>
                    <div>
                        <h4 class="text-lg font-bold text-white mb-2">关键词</h4>
                        <div class="flex flex-wrap gap-2">
                            ${paper.keywords.map(keyword => `
                                <span class="px-3 py-1 bg-blue-600 text-white text-sm rounded-full">${keyword}</span>
                            `).join('')}
                        </div>
                    </div>
                    <div class="flex items-center justify-between">
                        <div class="text-gray-400">
                            发表日期: ${paper.publishDate} • 引用: ${paper.citations}
                        </div>
                        <div class="space-x-3">
                            <button class="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700" onclick="window.open('${paper.pdfUrl}', '_blank')">
                                查看PDF
                            </button>
                            <button class="px-4 py-2 bg-green-600 text-white rounded hover:bg-green-700" onclick="utils.showNotification('已添加到收藏', 'success')">
                                收藏
                            </button>
                            
                        </div>
                    </div>
                </div>
            </div>
        `;

        document.body.appendChild(modal);
    }
};



// 报告生成功能
const reportUtils = {
    // 生成月度报告
    generateMonthlyReport() {
        utils.showNotification('正在生成月度报告...', 'info');
        
        // 模拟报告生成过程
        setTimeout(() => {
            const reportData = {
                month: '2025年11月',
                totalPapers: mockData.systemStatus.totalPapers,
                newThemes: mockData.themes.filter(t => t.trend === 'up').length,
                keyFindings: mockData.keyFindings.length,
                topTheme: mockData.themes.reduce((max, theme) => theme.count > max.count ? theme : max)
            };

            this.downloadReport(reportData);
            utils.showNotification('月度报告生成完成！', 'success');
        }, 2000);
    },

    // 下载报告
    downloadReport(data) {
        const content = `
月度学术动态分析报告 - ${data.month}

报告摘要:
- 总论文数量: ${utils.formatNumber(data.totalPapers)}
- 新增热门主题: ${data.newThemes}个
- 核心发现: ${data.keyFindings}项
- 最热主题: ${data.topTheme.name} (${data.topTheme.count}篇论文)

核心发现:
${mockData.keyFindings.map(finding => `
${finding.title}
${finding.description}
趋势: ${finding.trend} | 影响力: ${finding.impact}
`).join('\n')}

热门主题排行:
${mockData.themes.slice(0, 5).map((theme, index) => 
    `${index + 1}. ${theme.name}: ${theme.count}篇 (${theme.growth})`
).join('\n')}
        `;

        const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `学术动态报告_${data.month}.txt`;
        a.click();
        URL.revokeObjectURL(url);
    }
};

// 全局初始化
document.addEventListener('DOMContentLoaded', function() {
    // 根据页面类型初始化不同功能
    const currentPage = window.location.pathname.split('/').pop() || 'index.html';
    
    // search.html 有自己的初始化逻辑，不在这里初始化搜索
    if (currentPage !== 'search.html') {
        searchUtils.initSearch();
    }
    
    switch(currentPage) {
        case 'index.html':
        case '':
            pageInit.initDashboard();
            break;
        case 'themes.html':
            // 主题页面初始化
            break;
        case 'search.html':
            // 搜索页面有自己的初始化，在 search.html 中处理
            break;
        case 'config.html':
            // 配置页面初始化
            break;
    }

    // 全局事件监听
    document.addEventListener('click', function(e) {
        // 关闭模态框（排除带有 no-auto-close 类的元素）
        if (e.target.classList.contains('fixed') && e.target.classList.contains('bg-black') && !e.target.classList.contains('no-auto-close')) {
            e.target.remove();
        }
    });
});

// 导出到全局作用域
window.utils = utils;
window.mockData = mockData;
window.themeUtils = themeUtils;
window.paperUtils = paperUtils;
window.reportUtils = reportUtils;