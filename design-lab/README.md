# Photo Sieve 动效实验室

这里的网页演示图标变形、时间轴、矢量动画和 WebGL 渲染。桌面应用的打包流程会跳过此目录。

## 开发与验证

使用 Node.js 22.12 或更新的稳定版本。在本目录运行下面的命令。

```sh
npm ci
npm run build
npm run dev -- --port 4178 --strictPort
```

在另一个终端运行 `npx playwright install chromium` 和 `npm run verify`。检查覆盖 1120、700 和 390 像素宽度、减少动态效果设置以及控制台异常。

| 可选环境变量 | 用途 |
| --- | --- |
| `PLAYWRIGHT_CHROMIUM` | 选用本机已安装的 Chromium |
| `PHOTOSIEVE_LAB_URL` | 指向另一台本地预览服务器 |
| `PHOTOSIEVE_LAB_OUTPUT` | 指定验证报告和截图目录，默认使用本目录下的 `verification/` |

依赖版本由 `package-lock.json` 固定。个人设计稿、工具安装目录和机器配置请保留在本地。
