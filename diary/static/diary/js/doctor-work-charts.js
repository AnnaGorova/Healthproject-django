(() => {
    const dataNode = document.getElementById('doctor-work-chart-data');
    if (!dataNode || typeof Chart !== 'function') return;

    const stats = JSON.parse(dataNode.textContent);
    const palette = getComputedStyle(document.getElementById('doctor-work-stats'));
    const colors = {
        completed: '--work-completed',
        scheduled: '--work-scheduled',
        cancelled: '--work-cancelled',
        new: '--work-question-new',
        answered: '--work-question-answered',
        closed: '--work-question-closed',
    };
    const colorFor = status => palette.getPropertyValue(colors[status]).trim();
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    function renderChart(id, config) {
        const canvas = document.getElementById(id);
        if (!canvas) return;

        const container = canvas.parentElement;
        const fallback = container.nextElementSibling;
        container.hidden = false;
        try {
            new Chart(canvas, config);
            fallback.hidden = true;
        } catch {
            container.hidden = true;
        }
    }

    function renderDailyChart(id, days, statuses) {
        renderChart(id, {
            type: 'bar',
            data: {
                labels: days.map(({ day }) => {
                    const [, month, dayOfMonth] = day.split('-');
                    return `${dayOfMonth}.${month}`;
                }),
                datasets: statuses.map(({ status, label }, index) => ({
                    label,
                    data: days.map(day => day.segments[index].count),
                    backgroundColor: colorFor(status),
                    borderRadius: 4,
                    maxBarThickness: 42,
                })),
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: !reducedMotion,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { display: false },
                },
                scales: {
                    x: {
                        stacked: true,
                        grid: { display: false },
                        ticks: { autoSkip: true, maxRotation: 0, autoSkipPadding: 6, maxTicksLimit: 12 },
                    },
                    y: { stacked: true, beginAtZero: true, suggestedMax: 1, ticks: { precision: 0 } },
                },
            },
        });
    }

    renderDailyChart('doctor-work-appointments-chart', stats.chart, stats.status_chart);
    renderDailyChart('doctor-work-questions-chart', stats.question_chart, stats.question_statuses);

    if (stats.status_total) {
        renderChart('doctor-work-status-chart', {
            type: 'doughnut',
            data: {
                labels: stats.status_chart.map(({ label }) => label),
                datasets: [{
                    data: stats.status_chart.map(({ count }) => count),
                    backgroundColor: stats.status_chart.map(({ status }) => colorFor(status)),
                    borderWidth: 0,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '76%',
                animation: !reducedMotion,
                plugins: { legend: { display: false } },
            },
        });
    }
})();
