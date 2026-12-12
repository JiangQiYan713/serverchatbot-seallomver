# 网页语言文件 / Website language files

网页本身用简体中文写成；这里的每个 `<语言代码>.json` 是另一种语言，网页右上角的 🌐 可以切换（游客和登录页也可以）。

```json
{"_meta": {"name": "English", "fallback": ""},
 "strings": {"退出当前账号": "Log out", "共 {0} 条": "{0} in total"}}
```

- 键是网页上的中文原文，`{0}` `{1}` … 代表其中的数值或名字。
- 缺少的条目按 `_meta.fallback` 指定的语言补上（例如 `ja` → `en`），再缺就显示中文。
- 自己修改翻译时，不要直接改这里（更新后台外壳时会被覆盖）：在 `DataAndConfig/lang/<语言代码>.json` 里写同样格式、只包含要改的条目，它会覆盖这里的同名条目；新语言也可以这样添加。
- 新版本新增的文字可以用 `python tools/i18n_extract.py --check` 列出 en.json 里还缺的条目。
