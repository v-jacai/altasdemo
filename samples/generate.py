from pathlib import Path
from openpyxl import Workbook
from datetime import date

def generate(path, multiplier=1, bad=False, duplicate=False):
    wb=Workbook();s=wb.active;s.title='Sales';s.append(['sale_id','customer_id','amount','region','sale_date'] if not bad else ['sale_id','customer_id','wrong_amount','region','sale_date']);
    for i,(customer,amount,region) in enumerate([('C01',100,'East'),('C02',200,'West'),('C01',300,'East'),('C03',50,'North')],1):s.append([f'S{i:03}',customer,amount*multiplier,region,date(2026,1 if i<3 else 2,i)])
    t=wb.create_sheet('Customers');t.append(['customer_id','country','name']);t.append(['C01','UK','Example A']);t.append(['C02','US','Example B']);t.append(['C03','FR','Example C'])
    if duplicate:t.append(['C01','UK','Duplicate'])
    r=wb.create_sheet('Inventory');r.append(['sku','quantity']);r.append(['P1',10]);r.append(['P2',20]);wb.save(path)
if __name__=='__main__':
    root=Path(__file__).parent
    for name,m,b,d in [('sales_day1.xlsx',1,False,False),('sales_day2.xlsx',2,False,False),('sales_bad_schema.xlsx',1,True,False),('sales_duplicate_key.xlsx',1,False,True)]:generate(root/name,m,b,d)
