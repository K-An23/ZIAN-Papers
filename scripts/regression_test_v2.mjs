/**
 * ZIAN Papers 第二轮回归测试 - phenomena.html & solutions.html
 *
 * 使用 Playwright 浏览器自动化执行以下测试项：
 * 1. ECharts 统计图表渲染（懒加载 + 可见性）
 * 2. 分类筛选 0 条兜底
 * 3. 详情弹窗（不跳转 about:blank）
 * 4. JS 报错检查
 * 5. solutions.html 关联跳转
 *
 * 运行方式：
 *   node scripts/regression_test_v2.mjs 2>&1 | tee logs/regression_test_v2_$(date +%Y%m%d_%H%M%S).log
 */

import { chromium } from 'playwright';
import fs from 'fs';
import path from 'path';

const BASE = 'http://localhost:8000';
const TIMEOUT = 15000;

// 收集测试结果
const results = [];
function record(page, area, item, status, expected, actual, severity, evidence) {
  results.push({ page, area, item, status, expected, actual, severity, evidence });
  const tag = status === 'PASS' ? '✅ PASS' : status === 'FAIL' ? '❌ FAIL' : '⚠️ WARN';
  console.log(`\n${tag} [${page}] ${area} - ${item}`);
  console.log(`  预期: ${expected}`);
  console.log(`  实际: ${actual}`);
  if (severity) console.log(`  严重: ${severity}`);
  if (evidence) console.log(`  证据: ${evidence}`);
}

async function captureErrors(page, label) {
  const errors = [];
  page.on('pageerror', (err) => errors.push(`${err.message}`));
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(`[console.error] ${msg.text()}`);
  });
  return errors;
}

async function getErrors(page) {
  // 同时检查 window.__errors 和 Playwright 捕获的 pageerror
  const captured = await page.evaluate(() => {
    window.__errors = window.__errors || [];
    return JSON.stringify(window.__errors);
  });
  return captured;
}

async function testPhenomena() {
  console.log('\n' + '='.repeat(80));
  console.log('测试页面: phenomena.html');
  console.log('='.repeat(80));

  const browser = await chromium.launch({ headless: true, channel: 'chrome' });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
  });
  const page = await context.newPage();
  const pageErrors = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));
  page.on('console', (msg) => {
    if (msg.type() === 'error') pageErrors.push(`[console.error] ${msg.text()}`);
  });

  // 注入 window.__errors 收集器
  await page.addInitScript(() => {
    window.__errors = [];
    window.addEventListener('error', (e) => {
      window.__errors.push(e.message || String(e.error || e));
    });
  });

  try {
    // 1. 打开页面，等待列表加载
    console.log('\n--- 步骤1: 打开页面并等待列表加载 ---');
    await page.goto(`${BASE}/phenomena.html`, { waitUntil: 'networkidle', timeout: TIMEOUT });
    // 等待列表加载（"加载中..."消失，出现卡片或暂无数据）
    await page.waitForFunction(() => {
      const c = document.getElementById('phenomena-container');
      if (!c) return false;
      const t = c.textContent.trim();
      return !t.includes('加载中') && (c.querySelector('.glass-card') || t.includes('暂无数据'));
    }, { timeout: TIMEOUT });

    const listCount = await page.evaluate(() => {
      return document.querySelectorAll('#phenomena-container .glass-card').length;
    });
    const totalCount = await page.textContent('#total-count');
    console.log(`列表加载完成，卡片数: ${listCount}, 总计: ${totalCount}`);
    record(page, '页面加载', '列表加载', listCount > 0 || totalCount === '0' ? 'PASS' : 'FAIL',
      '列表加载完成，有卡片或显示暂无数据',
      `卡片数=${listCount}, 总计=${totalCount}`, null, `卡片数=${listCount}`);

    // 2. 统计图表测试
    console.log('\n--- 步骤2: ECharts 统计图表渲染 ---');
    // 找到统计图表入口按钮
    const toggleBtn = page.locator('#phen-stats-toggle-btn');
    const toggleVisible = await toggleBtn.isVisible().catch(() => false);
    console.log(`统计图入口按钮可见: ${toggleVisible}`);

    if (toggleVisible) {
      // 点击展开统计图
      await toggleBtn.click();
      await page.waitForTimeout(2000); // 等待 ECharts 懒加载和渲染

      const chartInfo = await page.evaluate(() => {
        const container = document.getElementById('phen-category-chart');
        const wrap = document.getElementById('phen-stats-chart-wrap');
        if (!container) return { error: '图表容器 #phen-category-chart 不存在' };
        const rect = container.getBoundingClientRect();
        const ow = container.offsetWidth;
        const oh = container.offsetHeight;
        let instance = null;
        try {
          instance = (typeof echarts !== 'undefined') ? echarts.getInstanceByDom(container) : null;
        } catch (e) {
          return { error: 'echarts 未定义: ' + e.message, offsetWidth: ow, offsetHeight: oh };
        }
        const canvas = container.querySelector('canvas');
        return {
          containerExists: true,
          wrapDisplay: wrap ? getComputedStyle(wrap).display : 'unknown',
          offsetWidth: ow,
          offsetHeight: oh,
          rectWidth: rect.width,
          rectHeight: rect.height,
          hasEchartsLib: typeof echarts !== 'undefined',
          hasInstance: !!instance,
          hasCanvas: !!canvas,
          canvasWidth: canvas ? canvas.width : 0,
          canvasHeight: canvas ? canvas.height : 0,
        };
      });

      console.log('图表信息:', JSON.stringify(chartInfo, null, 2));

      const chartOk = chartInfo && chartInfo.hasInstance && chartInfo.offsetWidth > 0 && chartInfo.offsetHeight > 0;
      record(page, '统计图表', 'ECharts 图表渲染',
        chartOk ? 'PASS' : 'FAIL',
        '点击统计图按钮后，ECharts 图表应渲染出可见图形，容器尺寸>0，有 ECharts 实例',
        chartOk ? '图表正常渲染' : `图表未正常渲染: ${JSON.stringify(chartInfo)}`,
        chartOk ? null : 'P1',
        JSON.stringify(chartInfo));

      // 收起再展开，测试可见性处理
      await toggleBtn.click();
      await page.waitForTimeout(500);
      await toggleBtn.click();
      await page.waitForTimeout(2000);

      const chartInfo2 = await page.evaluate(() => {
        const container = document.getElementById('phen-category-chart');
        const wrap = document.getElementById('phen-stats-chart-wrap');
        if (!container) return { error: 'no container' };
        let instance = null;
        try { instance = echarts.getInstanceByDom(container); } catch(e) {}
        const canvas = container.querySelector('canvas');
        return {
          wrapDisplay: wrap ? getComputedStyle(wrap).display : 'unknown',
          offsetWidth: container.offsetWidth,
          offsetHeight: container.offsetHeight,
          hasInstance: !!instance,
          hasCanvas: !!canvas,
          canvasWidth: canvas ? canvas.width : 0,
        };
      });
      console.log('收起再展开后图表信息:', JSON.stringify(chartInfo2));
      const chartOk2 = chartInfo2 && chartInfo2.hasInstance && chartInfo2.offsetWidth > 0;
      record(page, '统计图表', '收起再展开后图表可见性',
        chartOk2 ? 'PASS' : 'FAIL',
        '收起再展开后图表应重新可见且有实例',
        chartOk2 ? '正常' : `异常: ${JSON.stringify(chartInfo2)}`,
        chartOk2 ? null : 'P2',
        JSON.stringify(chartInfo2));
    } else {
      record(page, '统计图表', '统计图入口按钮', 'FAIL',
        '应存在 #phen-stats-toggle-btn 按钮且可见',
        '按钮不可见或不存在', 'P1', 'toggleVisible=false');
    }

    // 3. 分类筛选测试 - 有结果
    console.log('\n--- 步骤3: 分类筛选（有结果） ---');
    // 先选"全部"确保基线
    await page.click('#cat-btn-all');
    await page.waitForTimeout(500);
    const allCount = await page.textContent('#total-count');
    console.log(`"全部"分类下条数: ${allCount}`);

    // 尝试选择一个分类
    let catFound = false;
    const cats = ['性能', '精度', '训练稳定性', '泛化', '推理', '其他'];
    for (const cat of cats) {
      const btn = page.locator(`#cat-btn-${cat}`);
      const visible = await btn.isVisible().catch(() => false);
      if (visible) {
        await btn.click();
        await page.waitForTimeout(500);
        const filteredCount = await page.textContent('#total-count');
        const containerText = await page.textContent('#phenomena-container');
        console.log(`分类"${cat}"筛选后条数: ${filteredCount}, 容器文本片段: "${containerText.substring(0,60)}"`);

        // 如果有结果，记录
        if (parseInt(filteredCount) > 0) {
          record(page, '分类筛选', `分类"${cat}"有结果`,
            'PASS', '筛选后显示对应数量的结果',
            `条数=${filteredCount}`, null, `条数=${filteredCount}`);
          catFound = true;
        }
        // 继续测试其他分类，不break
      }
    }

    // 4. 分类筛选测试 - 0条结果兜底
    console.log('\n--- 步骤4: 分类筛选0条结果兜底 ---');
    // 先恢复全部
    await page.click('#cat-btn-all');
    await page.waitForTimeout(300);
    // 搜索一个不存在的关键词
    await page.fill('#search-input', 'zzz_nonexistent_keyword_xyz_12345');
    await page.click('button:has-text("搜索")');
    await page.waitForTimeout(3000);

    const searchResultCount = await page.textContent('#total-count');
    const searchContainerText = await page.textContent('#phenomena-container');
    console.log(`搜索不存在关键词后条数: ${searchResultCount}`);
    console.log(`容器文本: "${searchContainerText.substring(0,100)}"`);

    const hasEmptyTip = searchContainerText.includes('暂无数据') || searchContainerText.includes('无结果') || searchContainerText.includes('没有');
    const searchCountIs0 = parseInt(searchResultCount) === 0;
    record(page, '分类筛选', '0条结果兜底（搜索不存在关键词）',
      (searchCountIs0 && hasEmptyTip) ? 'PASS' : 'FAIL',
      '搜索不存在关键词应显示"暂无数据"提示，总计=0，不白屏不报错',
      `总计=${searchResultCount}, 有提示=${hasEmptyTip}, 容器文本="${searchContainerText.substring(0,80)}"`,
      (searchCountIs0 && hasEmptyTip) ? null : 'P1',
      `总计=${searchResultCount}, 容器="${searchContainerText.substring(0,80)}"`);

    // 再选一个分类（组合互斥条件）
    const catBtn = page.locator('#cat-btn-性能');
    const catVisible = await catBtn.isVisible().catch(() => false);
    if (catVisible) {
      await catBtn.click();
      await page.waitForTimeout(500);
      const comboCount = await page.textContent('#total-count');
      const comboText = await page.textContent('#phenomena-container');
      console.log(`组合筛选（不存在关键词+分类）后条数: ${comboCount}, 文本: "${comboText.substring(0,80)}"`);
      const comboHasTip = comboText.includes('暂无数据') || comboText.includes('无结果');
      record(page, '分类筛选', '组合筛选0条兜底（不存在关键词+分类）',
        (parseInt(comboCount) === 0 && comboHasTip) ? 'PASS' : 'FAIL',
        '组合筛选0条应显示暂无数据提示',
        `总计=${comboCount}, 有提示=${comboHasTip}`,
        (parseInt(comboCount) === 0 && comboHasTip) ? null : 'P2',
        `总计=${comboCount}, 容器="${comboText.substring(0,80)}"`);
    }

    // 恢复：清空搜索，选全部
    await page.fill('#search-input', '');
    await page.click('#cat-btn-all');
    await page.waitForTimeout(1000);

    // 5. 详情弹窗测试
    console.log('\n--- 步骤5: 详情弹窗（不跳转about:blank） ---');
    const currentUrl1 = page.url();
    console.log(`点击前URL: ${currentUrl1}`);

    // 找到第一个现象卡片并点击
    const firstCard = page.locator('#phenomena-container .glass-card .cursor-pointer').first();
    const cardExists = await firstCard.count().catch(() => 0);
    console.log(`找到卡片数: ${cardExists}`);

    if (cardExists > 0) {
      await firstCard.click();
      await page.waitForTimeout(1000);

      const currentUrl2 = page.url();
      const modalDisplay = await page.evaluate(() => {
        const m = document.getElementById('detail-modal');
        return m ? getComputedStyle(m).display : 'modal not found';
      });
      const detailContent = await page.evaluate(() => {
        const c = document.getElementById('detail-content');
        return c ? c.textContent.substring(0, 100) : '';
      });
      console.log(`点击后URL: ${currentUrl2}`);
      console.log(`弹窗display: ${modalDisplay}`);
      console.log(`详情内容片段: "${detailContent}"`);

      const notBlank = !currentUrl2.includes('about:blank');
      const modalShown = modalDisplay === 'flex';
      record(page, '详情弹窗', '点击查看详情为弹窗展示非跳转',
        (notBlank && modalShown) ? 'PASS' : 'FAIL',
        '点击详情应在当前页弹窗展示，不跳转到 about:blank',
        `URL=${currentUrl2}, 弹窗display=${modalDisplay}, 详情="${detailContent.substring(0,50)}"`,
        (notBlank && modalShown) ? null : 'P0',
        `URL=${currentUrl2}, display=${modalDisplay}`);

      // 关闭弹窗
      if (modalShown) {
        await page.click('#detail-modal button:has-text("×")').catch(() => {});
        await page.waitForTimeout(500);
      }
    } else {
      // 可能是搜索后没数据，重新刷新
      await page.click('button:has-text("刷新")').catch(() => {});
      await page.waitForTimeout(3000);
      const cardCount2 = await page.locator('#phenomena-container .glass-card .cursor-pointer').count();
      if (cardCount2 > 0) {
        await page.locator('#phenomena-container .glass-card .cursor-pointer').first().click();
        await page.waitForTimeout(1000);
        const currentUrl2 = page.url();
        const modalDisplay = await page.evaluate(() => {
          const m = document.getElementById('detail-modal');
          return m ? getComputedStyle(m).display : 'modal not found';
        });
        const notBlank = !currentUrl2.includes('about:blank');
        const modalShown = modalDisplay === 'flex';
        record(page, '详情弹窗', '点击查看详情为弹窗展示非跳转（刷新后）',
          (notBlank && modalShown) ? 'PASS' : 'FAIL',
          '点击详情应在当前页弹窗展示，不跳转到 about:blank',
          `URL=${currentUrl2}, 弹窗display=${modalDisplay}`,
          (notBlank && modalShown) ? null : 'P0',
          `URL=${currentUrl2}, display=${modalDisplay}`);
        if (modalShown) {
          await page.click('#detail-modal button:has-text("×")').catch(() => {});
          await page.waitForTimeout(500);
        }
      } else {
        record(page, '详情弹窗', '无法测试（无数据）', 'WARN',
          '应有数据可点击详情', '列表无数据，无法测试详情弹窗', 'P3', 'cardCount=0');
      }
    }

    // 6. JS 报错检查
    console.log('\n--- 步骤6: JS 报错检查 ---');
    const winErrors = await page.evaluate(() => JSON.stringify(window.__errors || []));
    const allErrors = [...pageErrors];
    console.log(`window.__errors: ${winErrors}`);
    console.log(`Playwright捕获的pageerror: ${JSON.stringify(allErrors)}`);

    const hasJSErrors = allErrors.length > 0 || (winErrors !== '[]' && winErrors !== 'null');
    record(page, 'JS报错', '无JS报错',
      !hasJSErrors ? 'PASS' : 'FAIL',
      '页面应无 JavaScript 报错',
      hasJSErrors ? `有报错: pageErrors=${JSON.stringify(allErrors)}, window.__errors=${winErrors}` : '无报错',
      hasJSErrors ? 'P2' : null,
      `pageErrors=${JSON.stringify(allErrors)}, window.__errors=${winErrors}`);

  } catch (e) {
    console.error('phenomena.html 测试异常:', e.message);
    console.error(e.stack);
    record(page, '异常', '测试执行', 'FAIL', '测试应正常执行', `异常: ${e.message}`, 'P0', e.stack);
  } finally {
    await page.close();
    await context.close();
    await browser.close();
  }
}

async function testSolutions() {
  console.log('\n' + '='.repeat(80));
  console.log('测试页面: solutions.html');
  console.log('='.repeat(80));

  const browser = await chromium.launch({ headless: true, channel: 'chrome' });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
  });
  const page = await context.newPage();
  const pageErrors = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));
  page.on('console', (msg) => {
    if (msg.type() === 'error') pageErrors.push(`[console.error] ${msg.text()}`);
  });

  await page.addInitScript(() => {
    window.__errors = [];
    window.addEventListener('error', (e) => {
      window.__errors.push(e.message || String(e.error || e));
    });
  });

  try {
    // 1. 打开页面，等待列表加载
    console.log('\n--- 步骤1: 打开页面并等待列表加载 ---');
    await page.goto(`${BASE}/solutions.html`, { waitUntil: 'networkidle', timeout: TIMEOUT });
    await page.waitForFunction(() => {
      const c = document.getElementById('solutions-container');
      if (!c) return false;
      const t = c.textContent.trim();
      return !t.includes('加载中') && (c.querySelector('.glass-card') || t.includes('暂无数据'));
    }, { timeout: TIMEOUT });

    const listCount = await page.evaluate(() => {
      return document.querySelectorAll('#solutions-container .glass-card').length;
    });
    const totalCount = await page.textContent('#total-count');
    console.log(`列表加载完成，卡片数: ${listCount}, 总计: ${totalCount}`);
    record(page, '页面加载', '列表加载', listCount > 0 || totalCount === '0' ? 'PASS' : 'FAIL',
      '列表加载完成', `卡片数=${listCount}, 总计=${totalCount}`, null, `卡片数=${listCount}`);

    // 2. 统计图表测试
    console.log('\n--- 步骤2: ECharts 统计图表渲染 ---');
    // solutions 的统计图默认展开，但有折叠按钮
    const statsContent = page.locator('#stats-content');
    let statsVisible = await statsContent.isVisible().catch(() => false);
    console.log(`统计区域初始可见: ${statsVisible}`);

    // 如果收起了，先展开
    if (!statsVisible) {
      await page.click('[onclick="toggleStatsSection()"]').catch(() => {});
      await page.waitForTimeout(500);
      statsVisible = await statsContent.isVisible().catch(() => false);
    }

    // 等待 ECharts 加载（setTimeout 800ms 懒加载）
    await page.waitForTimeout(2000);

    if (statsVisible) {
      // 检查状态分布饼图
      const statusChartInfo = await page.evaluate(() => {
        const container = document.getElementById('sol-status-chart');
        if (!container) return { error: 'no #sol-status-chart' };
        let instance = null;
        try { instance = (typeof echarts !== 'undefined') ? echarts.getInstanceByDom(container) : null; } catch(e) {}
        const canvas = container.querySelector('canvas');
        return {
          offsetWidth: container.offsetWidth,
          offsetHeight: container.offsetHeight,
          hasEchartsLib: typeof echarts !== 'undefined',
          hasInstance: !!instance,
          hasCanvas: !!canvas,
          canvasWidth: canvas ? canvas.width : 0,
          canvasHeight: canvas ? canvas.height : 0,
        };
      });
      console.log('状态分布饼图信息:', JSON.stringify(statusChartInfo));

      // 检查方案数柱状图
      const countChartInfo = await page.evaluate(() => {
        const container = document.getElementById('sol-count-chart');
        if (!container) return { error: 'no #sol-count-chart' };
        let instance = null;
        try { instance = (typeof echarts !== 'undefined') ? echarts.getInstanceByDom(container) : null; } catch(e) {}
        const canvas = container.querySelector('canvas');
        return {
          offsetWidth: container.offsetWidth,
          offsetHeight: container.offsetHeight,
          hasInstance: !!instance,
          hasCanvas: !!canvas,
          canvasWidth: canvas ? canvas.width : 0,
          canvasHeight: canvas ? canvas.height : 0,
        };
      });
      console.log('方案数柱状图信息:', JSON.stringify(countChartInfo));

      const chart1Ok = statusChartInfo && statusChartInfo.hasInstance && statusChartInfo.offsetWidth > 0 && statusChartInfo.offsetHeight > 0;
      const chart2Ok = countChartInfo && countChartInfo.hasInstance && countChartInfo.offsetWidth > 0 && countChartInfo.offsetHeight > 0;

      record(page, '统计图表', '状态分布饼图渲染',
        chart1Ok ? 'PASS' : 'FAIL',
        'ECharts 饼图应渲染出可见图形，容器尺寸>0，有实例',
        chart1Ok ? '正常' : JSON.stringify(statusChartInfo),
        chart1Ok ? null : 'P1',
        JSON.stringify(statusChartInfo));

      record(page, '统计图表', '方案数柱状图渲染',
        chart2Ok ? 'PASS' : 'FAIL',
        'ECharts 柱状图应渲染出可见图形，容器尺寸>0，有实例',
        chart2Ok ? '正常' : JSON.stringify(countChartInfo),
        chart2Ok ? null : 'P1',
        JSON.stringify(countChartInfo));

      // 测试收起再展开
      await page.click('[onclick="toggleStatsSection()"]').catch(() => {});
      await page.waitForTimeout(500);
      await page.click('[onclick="toggleStatsSection()"]').catch(() => {});
      await page.waitForTimeout(2000);

      const chartInfo2 = await page.evaluate(() => {
        const c1 = document.getElementById('sol-status-chart');
        const c2 = document.getElementById('sol-count-chart');
        let i1 = null, i2 = null;
        try {
          i1 = echarts.getInstanceByDom(c1);
          i2 = echarts.getInstanceByDom(c2);
        } catch(e) {}
        const cv1 = c1 ? c1.querySelector('canvas') : null;
        const cv2 = c2 ? c2.querySelector('canvas') : null;
        return {
          statusChart: { hasInstance: !!i1, offsetWidth: c1?.offsetWidth, hasCanvas: !!cv1, canvasWidth: cv1?.width },
          countChart: { hasInstance: !!i2, offsetWidth: c2?.offsetWidth, hasCanvas: !!cv2, canvasWidth: cv2?.width },
        };
      });
      console.log('收起再展开后:', JSON.stringify(chartInfo2));
      const chartOk2 = chartInfo2.statusChart.hasInstance && chartInfo2.countChart.hasInstance;
      record(page, '统计图表', '收起再展开后图表可见性',
        chartOk2 ? 'PASS' : 'FAIL',
        '收起再展开后两图表应仍有实例',
        chartOk2 ? '正常' : JSON.stringify(chartInfo2),
        chartOk2 ? null : 'P2',
        JSON.stringify(chartInfo2));
    } else {
      record(page, '统计图表', '统计区域', 'FAIL', '统计区域应可见', '不可见', 'P1', 'statsVisible=false');
    }

    // 3. 分类筛选0条兜底
    console.log('\n--- 步骤3: 状态筛选0条结果兜底 ---');
    // 搜索不存在关键词
    await page.fill('#search-input', 'zzz_nonexistent_xyz_999');
    await page.click('button:has-text("搜索")');
    await page.waitForTimeout(3000);

    const searchCount = await page.textContent('#total-count');
    const searchText = await page.textContent('#solutions-container');
    console.log(`搜索不存在关键词后条数: ${searchCount}, 文本: "${searchText.substring(0,80)}"`);
    const searchHasTip = searchText.includes('暂无数据') || searchText.includes('无结果');
    record(page, '分类筛选', '0条结果兜底（搜索不存在关键词）',
      (parseInt(searchCount) === 0 && searchHasTip) ? 'PASS' : 'FAIL',
      '搜索不存在关键词应显示暂无数据',
      `总计=${searchCount}, 有提示=${searchHasTip}, 文本="${searchText.substring(0,60)}"`,
      (parseInt(searchCount) === 0 && searchHasTip) ? null : 'P1',
      `总计=${searchCount}, 文本="${searchText.substring(0,60)}"`);

    // 恢复
    await page.fill('#search-input', '');
    await page.click('button:has-text("搜索")');
    await page.waitForTimeout(2000);

    // 4. 详情弹窗测试
    console.log('\n--- 步骤4: 详情弹窗（不跳转about:blank） ---');
    const urlBefore = page.url();
    console.log(`点击前URL: ${urlBefore}`);

    const firstCard = page.locator('#solutions-container .glass-card [onclick*="showDetailById"], #solutions-container .glass-card .cursor-pointer').first();
    const cardCount = await firstCard.count().catch(() => 0);
    console.log(`找到可点击卡片数: ${cardCount}`);

    if (cardCount > 0) {
      await firstCard.click();
      await page.waitForTimeout(1000);

      const urlAfter = page.url();
      const modalDisplay = await page.evaluate(() => {
        const m = document.getElementById('detail-modal');
        return m ? getComputedStyle(m).display : 'not found';
      });
      const detailProblem = await page.evaluate(() => {
        const d = document.getElementById('detail-problem');
        return d ? d.textContent.substring(0, 80) : '';
      });
      console.log(`点击后URL: ${urlAfter}`);
      console.log(`弹窗display: ${modalDisplay}`);
      console.log(`问题描述片段: "${detailProblem}"`);

      const notBlank = !urlAfter.includes('about:blank') && urlAfter === urlBefore;
      const modalShown = modalDisplay === 'flex';
      record(page, '详情弹窗', '点击查看详情为弹窗展示非跳转',
        (notBlank && modalShown) ? 'PASS' : 'FAIL',
        '点击详情应弹窗展示，不跳转 about:blank',
        `URL=${urlAfter}, display=${modalDisplay}, 内容="${detailProblem}"`,
        (notBlank && modalShown) ? null : 'P0',
        `URL=${urlAfter}, display=${modalDisplay}`);

      // 5. 关联现象/论文跳转测试
      console.log('\n--- 步骤5: 关联论文跳转测试 ---');
      // 检查详情弹窗中是否有"查看详情"按钮（方案详情）
      const solDetailBtn = page.locator('#detail-solutions button:has-text("查看详情")').first();
      const solBtnCount = await solDetailBtn.count().catch(() => 0);
      console.log(`方案详情按钮数: ${solBtnCount}`);

      if (solBtnCount > 0) {
        const urlBeforeSol = page.url();
        await solDetailBtn.click();
        await page.waitForTimeout(1000);

        const urlAfterSol = page.url();
        const solModalDisplay = await page.evaluate(() => {
          const m = document.getElementById('solution-detail-modal');
          return m ? getComputedStyle(m).display : 'not found';
        });
        const solContent = await page.evaluate(() => {
          const c = document.getElementById('sol-content');
          return c ? c.textContent.substring(0, 80) : '';
        });
        console.log(`方案详情 - URL: ${urlAfterSol}, display: ${solModalDisplay}, 内容: "${solContent}"`);

        const solNotBlank = !urlAfterSol.includes('about:blank');
        const solModalShown = solModalDisplay === 'flex';
        record(page, '关联跳转', '方案查看详情弹窗',
          (solNotBlank && solModalShown) ? 'PASS' : 'FAIL',
          '点击方案"查看详情"应弹窗展示方案内容，不跳转',
          `URL=${urlAfterSol}, display=${solModalDisplay}, 内容="${solContent}"`,
          (solNotBlank && solModalShown) ? null : 'P0',
          `URL=${urlAfterSol}, display=${solModalDisplay}`);

        // 检查方案弹窗中的论文标题链接
        const paperLink = page.locator('#sol-paper-title span[onclick*="showPaperSummary"]').first();
        const paperLinkCount = await paperLink.count().catch(() => 0);
        if (paperLinkCount > 0) {
          const urlBeforePaper = page.url();
          await paperLink.click();
          await page.waitForTimeout(1500);

          const urlAfterPaper = page.url();
          const paperModalDisplay = await page.evaluate(() => {
            const m = document.getElementById('paper-summary-modal');
            return m ? getComputedStyle(m).display : 'not found';
          });
          const paperTitle = await page.evaluate(() => {
            const t = document.getElementById('paper-summary-title');
            return t ? t.textContent.substring(0, 60) : '';
          });
          console.log(`论文摘要 - URL: ${urlAfterPaper}, display: ${paperModalDisplay}, 标题: "${paperTitle}"`);

          const paperNotBlank = !urlAfterPaper.includes('about:blank');
          const paperModalShown = paperModalDisplay === 'flex';
          record(page, '关联跳转', '论文标题链接弹窗',
            (paperNotBlank && paperModalShown) ? 'PASS' : 'FAIL',
            '点击论文标题应弹窗展示论文摘要，不跳转死链',
            `URL=${urlAfterPaper}, display=${paperModalDisplay}, 标题="${paperTitle}"`,
            (paperNotBlank && paperModalShown) ? null : 'P1',
            `URL=${urlAfterPaper}, display=${paperModalDisplay}`);

          // 关闭论文摘要弹窗
          await page.click('#paper-summary-modal button:has-text("×")').catch(() => {});
          await page.waitForTimeout(300);
        } else {
          record(page, '关联跳转', '论文标题链接', 'WARN',
            '应有论文标题可点击链接', '未找到论文标题链接或无关联论文', 'P3', 'paperLinkCount=0');
        }

        // 关闭方案详情弹窗
        await page.click('#solution-detail-modal button:has-text("×")').catch(() => {});
        await page.waitForTimeout(300);
      } else {
        record(page, '关联跳转', '方案查看详情', 'WARN',
          '应有方案可点击查看详情', '无方案或无查看详情按钮', 'P3', `solBtnCount=${solBtnCount}`);
      }

      // 关闭主详情弹窗
      await page.click('#detail-modal button:has-text("×")').catch(() => {});
      await page.waitForTimeout(300);
    } else {
      // 刷新后重试
      await page.click('button:has-text("刷新")').catch(() => {});
      await page.waitForTimeout(3000);
      const cardCount2 = await page.locator('#solutions-container .glass-card [onclick*="showDetailById"], #solutions-container .glass-card .cursor-pointer').count();
      if (cardCount2 > 0) {
        await page.locator('#solutions-container .glass-card [onclick*="showDetailById"], #solutions-container .glass-card .cursor-pointer').first().click();
        await page.waitForTimeout(1000);
        const urlAfter = page.url();
        const modalDisplay = await page.evaluate(() => {
          const m = document.getElementById('detail-modal');
          return m ? getComputedStyle(m).display : 'not found';
        });
        record(page, '详情弹窗', '点击查看详情（刷新后）',
          (!urlAfter.includes('about:blank') && modalDisplay === 'flex') ? 'PASS' : 'FAIL',
          '弹窗展示非跳转', `URL=${urlAfter}, display=${modalDisplay}`,
          (!urlAfter.includes('about:blank') && modalDisplay === 'flex') ? null : 'P0',
          `URL=${urlAfter}, display=${modalDisplay}`);
        await page.click('#detail-modal button:has-text("×")').catch(() => {});
      } else {
        record(page, '详情弹窗', '无法测试（无数据）', 'WARN', '应有数据', '无数据', 'P3', 'cardCount=0');
      }
    }

    // 6. JS 报错检查
    console.log('\n--- 步骤6: JS 报错检查 ---');
    const winErrors = await page.evaluate(() => JSON.stringify(window.__errors || []));
    console.log(`window.__errors: ${winErrors}`);
    console.log(`Playwright pageerror: ${JSON.stringify(pageErrors)}`);
    const hasJSErrors = pageErrors.length > 0 || (winErrors !== '[]' && winErrors !== 'null');
    record(page, 'JS报错', '无JS报错',
      !hasJSErrors ? 'PASS' : 'FAIL',
      '页面应无 JavaScript 报错',
      hasJSErrors ? `有报错: ${JSON.stringify(pageErrors)}, window.__errors=${winErrors}` : '无报错',
      hasJSErrors ? 'P2' : null,
      `pageErrors=${JSON.stringify(pageErrors)}, window.__errors=${winErrors}`);

  } catch (e) {
    console.error('solutions.html 测试异常:', e.message);
    console.error(e.stack);
    record(page, '异常', '测试执行', 'FAIL', '测试应正常执行', `异常: ${e.message}`, 'P0', e.stack);
  } finally {
    await page.close();
    await context.close();
    await browser.close();
  }
}

// 主函数
async function main() {
  console.log('ZIAN Papers 第二轮回归测试');
  console.log(`开始时间: ${new Date().toISOString()}`);
  console.log(`后端地址: ${BASE}`);

  await testPhenomena();
  await testSolutions();

  // 汇总
  console.log('\n' + '='.repeat(80));
  console.log('测试汇总');
  console.log('='.repeat(80));
  let pass = 0, fail = 0, warn = 0;
  for (const r of results) {
    if (r.status === 'PASS') pass++;
    else if (r.status === 'FAIL') fail++;
    else warn++;
  }
  console.log(`总计: ${results.length} 项 | PASS: ${pass} | FAIL: ${fail} | WARN: ${warn}`);
  console.log(`结束时间: ${new Date().toISOString()}`);

  // 输出所有FAIL项
  const fails = results.filter(r => r.status === 'FAIL');
  if (fails.length > 0) {
    console.log('\n--- 失败项详情 ---');
    for (const f of fails) {
      console.log(`[${f.severity}] [${f.page}] ${f.area} - ${f.item}`);
      console.log(`  预期: ${f.expected}`);
      console.log(`  实际: ${f.actual}`);
    }
  }
}

main().catch((e) => {
  console.error('致命错误:', e);
  process.exit(1);
});
