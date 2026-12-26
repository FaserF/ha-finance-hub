import json
import sys

# Verify all three files
files = {
    'strings.json': 'custom_components/finance_hub/strings.json',
    'en.json': 'custom_components/finance_hub/translations/en.json',
    'de.json': 'custom_components/finance_hub/translations/de.json'
}

all_ok = True
for name, path in files.items():
    with open(path) as f:
        data = json.load(f)
    
    missing = []
    total_desc = 0
    
    def check_section(obj, prefix=''):
        nonlocal missing, total_desc
        if isinstance(obj, dict):
            if 'data' in obj and 'data_description' in obj:
                for field in obj['data']:
                    if field not in obj['data_description']:
                        missing.append(f'{prefix}.data[{field}]')
                    else:
                        total_desc += 1
            for k, v in obj.items():
                if k not in ('data', 'data_description'):
                    check_section(v, f'{prefix}.{k}')
    
    check_section(data)
    
    status = 'OK' if not missing else 'FAIL'
    if missing:
        all_ok = False
    print(f'{name}: {status} - {total_desc} data_description entries, {len(missing)} missing fields')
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