from pathlib import Path

path = Path("/home/qbw-user/private/workspace/seed_run.py")
text = path.read_text(encoding="utf-8")

old_arg = '''    parser.add_argument("--stop-loss", type=float, default=10.0)
    parser.add_argument("--hold-days", type=int, default=999)
    parser.add_argument("--tag", default="stop10")'''
new_arg = '''    parser.add_argument("--stop-loss", type=float, default=10.0)
    parser.add_argument("--hold-days", type=int, default=999)
    parser.add_argument("--max-positions", type=int, default=5)
    parser.add_argument("--exclude-st", type=int, default=1)
    parser.add_argument("--tag", default="stop10")'''
assert text.count(old_arg) == 1
text = text.replace(old_arg, new_arg)

old_params = '''                "params": {
                    "seed": args.seed,
                    "hold_days": args.hold_days,
                    "stop_loss": args.stop_loss,
                },'''
new_params = '''                "params": {
                    "seed": args.seed,
                    "hold_days": args.hold_days,
                    "stop_loss": args.stop_loss,
                    "max_positions": args.max_positions,
                    "exclude_st": bool(args.exclude_st),
                },'''
assert text.count(old_params) == 1
text = text.replace(old_params, new_params)
path.write_text(text, encoding="utf-8")
print("patched runner")
