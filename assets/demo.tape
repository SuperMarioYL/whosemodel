# WhoseModel offline demo.
#
# Recorded with `vhs assets/demo.tape` from the repository root.  Both endpoints
# are fixtures/mock_relay.py personas, so this never calls a vendor API and every
# model, tokenizer and answer in the recording is synthetic.  `profiles/` is
# gitignored; the profile digest shown in the gif is that run's own file hash, so
# it differs from the transcript in docs/demo.txt.

Output assets/demo.gif

Set Shell "bash"
Set FontFamily "JetBrains Mono"
Set FontSize 13
Set Width 1400
Set Height 860
Set Padding 16
Set TypingSpeed 32ms
Set Framerate 20
Set Theme {"background": "#0f1015", "foreground": "#e6e6ee", "cursor": "#6C5CE7", "selection": "#2f2a52", "black": "#1b1c22", "red": "#e05c6e", "green": "#57c98b", "yellow": "#e8c07d", "blue": "#7aa2f7", "magenta": "#c09cf5", "cyan": "#6dd3e0", "white": "#e6e6ee"}

Hide
Type "clear"
Enter
Show

Type "# 全程离线：两个端点都是仓库自带的 mock relay，模型与回答都是合成的"
Enter
Sleep 700ms

Type "python3 fixtures/mock_relay.py --persona official --port 8787 --quiet &"
Enter
Sleep 900ms

Type "uv run whosemodel calibrate --base-url http://127.0.0.1:8787/v1 --key mock --model deepseek-flash -o profiles/deepseek-mock.json"
Enter
Sleep 2500ms

Type "python3 fixtures/mock_relay.py --persona swapped --port 8788 --quiet &"
Enter
Sleep 900ms

Type "uv run whosemodel check --base-url http://127.0.0.1:8788/v1 --key mock --model deepseek-flash --profile profiles/deepseek-mock.json; echo 退出码=$?"
Enter
Sleep 2500ms

Hide
Type "clear"
Enter
Show

Type "# 同一份档案、同一组探针：唯一变化是 base-url"
Enter
Sleep 700ms

Type "uv run whosemodel check --base-url http://127.0.0.1:8787/v1 --key mock --model deepseek-flash --profile profiles/deepseek-mock.json; echo 退出码=$?"
Enter
Sleep 4000ms

Hide
Type "kill %1 %2 2>/dev/null"
Enter
Sleep 300ms
