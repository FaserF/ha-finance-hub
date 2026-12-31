import json
import sys

# Verify all three files
files = {
    'strings.json': 'custom_components/finance_hub/strings.json',
    'en.json': 'custom_components/finance_hub/translations/en.json',
    'de.json': 'custom_components/finance_hub/translations/de.json'
}

def check_section(obj: object, missing: list[str], total_desc: list[int], prefix: str = '') -> None:
    if isinstance(obj, dict):
        if 'data' in obj and 'data_description' in obj:
            for field in obj['data']:
                if field not in obj['data_description']:
                    missing.append(f'{prefix}.data[{field}]')
                else:
                    total_desc[0] += 1
        for k, v in obj.items():
            if k not in ('data', 'data_description'):
                check_section(v, missing, total_desc, f'{prefix}.{k}')


all_ok = True
for name, path in files.items():
    with open(path) as f:
        data = json.load(f)

    missing: list[str] = []
    total_desc: list[int] = [0]
    check_section(data, missing, total_desc)

    status = 'OK' if not missing else 'FAIL'
    if missing:
        all_ok = False
    print(f'{name}: {status} - {total_desc[0]} data_description entries, {len(missing)} missing fields')
    if missing:
        for m in missing[:5]:
            print(f'  MISSING: {m}')
        if len(missing) > 5:
            print(f'  ... and {len(missing)-5} more')

print()
if all_ok:
    print('All data_description fields present in all three files!')
else:
    print('Some fields are still missing!')
    sys.exit(1)
