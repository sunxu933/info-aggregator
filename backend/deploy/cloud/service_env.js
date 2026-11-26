/* 服务环境变量读写小工具（走 wxcloud CLI 同一套 API 与凭据）。
 *
 * 背景: `wxcloud run:deploy --envParams` 会把 ServiceBaseConfig.EnvParams
 * **整体替换**成命令行传入的那一份 (见 CLI deploy.js updateEnvParams:
 * Object.assign({}, lastConfig, {EnvParams: JSON.stringify(新键值对)})。
 * 直接传部分键会把 DATABASE_URL / WECHAT_SECRET 这类存量键弄丢。
 *
 * 所以正确姿势是: 先 DescribeServiceBaseConfig 读出现有 EnvParams,
 * 在其上合并增量键, 再把**全量**合并结果传回 run:deploy --envParams。
 *
 * 用法:
 *   node service_env.js keys -e <envId> -s <service>       # 只打印键名与值长度
 *   node service_env.js merge -e <envId> -s <service> \
 *        --set K=V [--set K=V ...] --out <file>            # 合并后写文件(含密钥, 勿提交)
 *
 * 凭据: 复用 ~/.wxcloudconfig (wxcloud login 已登录)。
 */
'use strict';
const fs = require('fs');
const path = require('path');
const os = require('os');

// 让 CLI 自己的模块可被 require
const CLI_LIB = path.resolve(os.homedir(), 'AppData/Roaming/npm/node_modules/@wxcloud/cli/lib');
const api = require(path.join(CLI_LIB, 'api'));
const common = require(path.join(CLI_LIB, 'api/common'));

function parseArgs(argv) {
  const args = { sets: [] };
  args.mode = argv.shift();
  while (argv.length) {
    const a = argv.shift();
    if (a === '-e') args.envId = argv.shift();
    else if (a === '-s') args.service = argv.shift();
    else if (a === '--set') args.sets.push(argv.shift());
    else if (a === '--out') args.out = argv.shift();
    else throw new Error(`未知参数: ${a}`);
  }
  if (!args.envId || !args.service) throw new Error('需要 -e <envId> -s <service>');
  return args;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  common.setApiCommonParameters({ region: 'ap-shanghai' });

  const { ServiceBaseConfig } = await api.DescribeServiceBaseConfig({
    EnvId: args.envId,
    ServerName: args.service,
  });
  const raw = (ServiceBaseConfig && ServiceBaseConfig.EnvParams) || '{}';
  let current = {};
  try {
    current = JSON.parse(raw);
  } catch (e) {
    console.error('现有 EnvParams 不是合法 JSON, 长度:', raw.length);
    process.exit(1);
  }

  if (args.mode === 'keys') {
    console.log('EnvParams 现有键 (值不显示):');
    for (const k of Object.keys(current).sort()) {
      console.log(`  ${k}  (len=${String(current[k]).length})`);
    }
    console.log('Conf 其它字段:', Object.keys(ServiceBaseConfig || {}).filter(k => k !== 'EnvParams').sort().join(', ') || '(无)');
    return;
  }

  if (args.mode === 'merge') {
    if (!args.sets.length || !args.out) throw new Error('merge 需要 --set K=V 与 --out <file>');
    const merged = { ...current };
    for (const pair of args.sets) {
      const i = pair.indexOf('=');
      if (i <= 0) throw new Error(`--set 需要 K=V 形式: ${pair}`);
      merged[pair.slice(0, i)] = pair.slice(i + 1);
    }
    // 拼回 k=v&k=v; 校验值里没有会破坏格式的字符
    const bad = [];
    const str = Object.entries(merged)
      .map(([k, v]) => {
        if (/[&#]/.test(String(v))) bad.push(k);
        return `${k}=${v}`;
      })
      .join('&');
    if (bad.length) {
      console.error('以下键的值含 & 或 #, 会破坏 k=v&k=v 格式, 请先处理:', bad.join(', '));
      process.exit(1);
    }
    fs.writeFileSync(args.out, str, 'utf8');
    console.log(`合并完成: 共 ${Object.keys(merged).length} 个键 (原 ${Object.keys(current).length} + 更新 ${args.sets.length}) -> ${args.out}`);
    console.log('更新键:', args.sets.map(s => s.split('=')[0]).join(', '));
    return;
  }

  throw new Error(`未知模式: ${args.mode}`);
}

main().catch(err => {
  console.error('失败:', err.message || err);
  process.exit(1);
});
