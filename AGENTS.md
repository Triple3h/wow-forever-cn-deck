# 项目约定

- 面向 Steam Deck 国服《魔兽世界：无限》，只配置 `_forever_`。运行时保持零第三方依赖。
- 识别到已有安装不代表可以覆盖或卸载。默认保留玩家的启动参数、插件、设置和自定义封面。
- 测试用临时目录模拟 Steam 和游戏环境。运行 `PYTHONPATH=src python3 -m unittest discover -s tests -v`。
- 玩家能感知的改动记入 [CHANGELOG.md](CHANGELOG.md) 的「未发布」。发版时按 [版本维护](README.md#版本维护) 统一同步版本号。
