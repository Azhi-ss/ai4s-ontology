from pathlib import Path
import csv,io,math,re,textwrap
from decimal import Decimal
import fitz
from PIL import Image,ImageDraw,ImageFont,ImageSequence
from .store import stable

SUPPORTED={'.docx','.pdf','.png','.jpg','.jpeg','.webp','.tif','.tiff','.bmp','.xlsx','.csv','.txt','.md'}

def display_cell(cell):
 value=cell.value;fmt=cell.number_format or 'General'
 if isinstance(value,(int,float))and not isinstance(value,bool):
  # Only reproduce explicitly supported formats; never guess scientific/locale formats.
  if re.fullmatch(r'0(?:\.0+)?%?',fmt):
   percent=fmt.endswith('%');pattern=fmt.rstrip('%');places=len(pattern.split('.')[1])if '.'in pattern else 0
   number=Decimal(str(value))*(100 if percent else 1)
   return format(number,f'.{places}f')+('%'if percent else'')
  if fmt not in ['General','@']:return f'{value} [原始缓存值；显示格式={fmt}，需人工核对]'
 return value

class Parser:
 def __init__(self,config,kb,doc,folder):
  self.cfg=config;self.kb=kb;self.doc=doc;self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=True);self.assets=[]
 def add(self,kind,locator,text=None,path=None,structured=None,native=''):
  n=len(self.assets);self.assets.append(dict(id=stable(self.kb,self.doc,n),ordinal=n,kind=kind,locator=locator,text=text,path=str(path)if path else None,structured=structured or{},native_text=native,status='ready'if text is not None else'pending'))
 def tiles(self,image,locator,structured=None,native=''):
  image=image.convert('RGB');w,h=image.size;side=int(self.cfg['image_tile_side']);overlap=int(self.cfg['image_overlap'])
  if w*h>70_000_000:raise ValueError('图片像素过大，请降低分辨率或拆分文件')
  step=side-overlap
  for y in range(0,h,step):
   for x in range(0,w,step):
    box=(x,y,min(x+side,w),min(y+side,h));region=dict(locator,pixel_region=list(box),image_size=[w,h])
    filename=self.folder/f'asset_{len(self.assets):06}.png';image.crop(box).save(filename)
    self.add('visual',region,path=filename,structured=structured,native=native)
    if x+side>=w:break
   if y+side>=h:break
 def parse(self,path):
  path=Path(path);ext=path.suffix.lower()
  if ext not in SUPPORTED:raise ValueError('暂不支持该格式；旧版.doc请先另存为.docx')
  if ext=='.pdf':self.pdf(path)
  elif ext=='.docx':self.docx(path)
  elif ext in ['.xlsx','.csv']:self.sheet(path)
  elif ext in ['.txt','.md']:
   text=path.read_text(encoding='utf-8-sig');self.add('native',{'source':'text'},text=text)
  else:
   with Image.open(path)as img:
    for i,frame in enumerate(ImageSequence.Iterator(img)):
     if i>=int(self.cfg['max_pages']):raise ValueError('图片帧数超过上限')
     self.tiles(frame,{'frame':i+1,'source':'image'})
  if not self.assets:raise ValueError('没有可处理内容')
  return self.assets
 def pdf(self,path):
  with fitz.open(path)as pdf:
   if pdf.needs_pass:raise ValueError('PDF已加密，请先提供可读取版本')
   if len(pdf)>int(self.cfg['max_pages']):raise ValueError('PDF超过页数上限，请拆分后上传')
   for i,page in enumerate(pdf):
    scale=int(self.cfg['render_dpi'])/72
    pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
    image=Image.frombytes('RGB',[pix.width,pix.height],pix.samples)
    self.tiles(image,{'pdf_page':i+1,'source':'pdf'},native=page.get_text())
 def docx(self,path):
  from docx import Document
  from docx.text.paragraph import Paragraph
  from docx.table import Table
  from docx.oxml.ns import qn
  doc=Document(path);para=0;table=0
  for child in doc.element.body.iterchildren():
   if child.tag==qn('w:p'):
    p=Paragraph(child,doc);para+=1
    if p.text.strip():
     style=p.style.name if p.style else''
     heading=bool(re.search(r'heading|标题',style,re.I))
     self.add('native',{'paragraph':para,'source':'docx','heading_level':1 if heading else 0},text=p.text)
    for drawing in child.xpath('.//a:blip'):
     rid=drawing.get(qn('r:embed'))
     if rid and rid in doc.part.related_parts:
      data=doc.part.related_parts[rid].blob
      try:
       with Image.open(io.BytesIO(data))as image:self.tiles(image,{'paragraph':para,'source':'docx_embedded_image'})
      except (OSError,ValueError):raise ValueError('Word含无法读取的嵌入图片，请转换为PNG或PDF')from None
   elif child.tag==qn('w:tbl'):
    table+=1;t=Table(child,doc);rows=[[c.text for c in row.cells]for row in t.rows]
    self.render_table(rows,{'table':table,'source':'docx_table'})
  # Headers/footers are source blocks too, rather than silently discarded.
  seen=set()
  for n,section in enumerate(doc.sections,1):
   for kind,container in [('header',section.header),('footer',section.footer)]:
    for p in container.paragraphs:
     if p.text.strip()and (kind,p.text)not in seen:
      seen.add((kind,p.text));self.add('native',{'section':n,'source':'docx_'+kind},text=p.text)
 def font(self):
  for f in ['C:/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/simhei.ttf','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']:
   if Path(f).exists():return ImageFont.truetype(f,18)
  raise ValueError('没有可用中文字体，无法可靠渲染表格')
 def render_table(self,rows,locator,cell_metadata=None):
  if not rows:return
  count=sum(len(r)for r in rows)
  if count>int(self.cfg['max_cells']):raise ValueError('表格单元格过多，请拆分文件')
  cols=max(map(len,rows));font=self.font();cellw=180
  for r0 in range(0,len(rows),24):
   for c0 in range(0,cols,7):
    # Repeat first 2 rows for each later vertical region, retaining their real row numbers.
    indices=(list(range(min(2,len(rows))))if r0 else[])+list(range(r0,min(r0+24,len(rows))))
    subset=[];heights=[]
    for ri in indices:
     row=[]
     for ci in range(c0,min(c0+7,cols)):
      value=str(rows[ri][ci])if ci<len(rows[ri])and rows[ri][ci]is not None else''
      if len(value)>6000:raise ValueError('单元格文本过长，请改用正文文档或拆分表格')
      lines=[]
      for line in value.splitlines()or['']:
       acc=''
       for char in line:
        if font.getlength(acc+char)>cellw-14:lines.append(acc);acc=char
        else:acc+=char
       lines.append(acc)
      row.append(lines)
     subset.append(row);heights.append(max(40,max((len(x)for x in row),default=1)*25+16))
    image=Image.new('RGB',((min(7,cols-c0))*cellw+1,sum(heights)+45),'white');draw=ImageDraw.Draw(image)
    title=f'{locator.get("sheet", "表格")} 行{r0+1}-{min(r0+24,len(rows))} 列{c0+1}-{min(c0+7,cols)}'
    draw.text((8,8),title,font=font,fill='black');y=42
    for ri,row in enumerate(subset):
     for ci,lines in enumerate(row):
      x=ci*cellw;draw.rectangle((x,y,x+cellw,y+heights[ri]),outline='#334155',fill='#eff2f4'if indices[ri]<2 else'white')
      draw.multiline_text((x+6,y+5),'\n'.join(lines),font=font,fill='black',spacing=3)
     y+=heights[ri]
    data={'row_indices':[i+1 for i in indices],'column_start':c0+1,'rows':[[str(rows[i][j])if j<len(rows[i])and rows[i][j]is not None else'' for j in range(c0,min(c0+7,cols))]for i in indices]}
    if cell_metadata:data['cell_metadata']=[m for m in cell_metadata if m['row']-1 in indices and c0<m['column']<=min(c0+7,cols)]
    self.tiles(image,dict(locator,row_start=r0+1,row_end=min(r0+24,len(rows)),column_start=c0+1,column_end=min(c0+7,cols)),structured=data)
 def sheet(self,path):
  if path.suffix.lower()=='.csv':
   raw=path.read_bytes()
   try:text=raw.decode('utf-8-sig')
   except UnicodeDecodeError:text=raw.decode('gb18030')
   self.render_table(list(csv.reader(io.StringIO(text))),{'sheet':path.stem,'source':'csv'});return
  from openpyxl import load_workbook
  values=load_workbook(path,data_only=True,read_only=False);formula=load_workbook(path,data_only=False,read_only=False)
  try:
   for ws in values:
    if ws.max_row*ws.max_column>int(self.cfg['max_cells']):raise ValueError('工作表范围过大，请清理空白格式或拆分')
    rows=[];formula_cells=[];cell_metadata=[]
    for ri,row in enumerate(ws.iter_rows(),1):
     valuesrow=[]
     for ci,c in enumerate(row,1):
      value=display_cell(c);f=formula[ws.title].cell(ri,ci)
      if c.value is not None:cell_metadata.append({'row':ri,'column':ci,'coordinate':c.coordinate,'cached_value':str(c.value),'number_format':c.number_format,'formula':f.value if f.data_type=='f'else None})
      if f.data_type=='f'and value is None:value='[公式无缓存值] '+str(f.value);formula_cells.append(f.coordinate)
      valuesrow.append(value)
     rows.append(valuesrow)
    locator={'sheet':ws.title,'source':'xlsx','formula_without_cache':formula_cells[:100],'merged_ranges':[str(x)for x in ws.merged_cells.ranges]}
    if formula[ws.title]._charts:locator['warning']='工作表含原生图表，未转录图表；请另行导出PDF'
    self.render_table(rows,locator,cell_metadata)
    for i,image in enumerate(formula[ws.title]._images):
     with Image.open(io.BytesIO(image._data()))as im:self.tiles(im,{'sheet':ws.title,'image':i+1,'source':'xlsx_image'})
  finally:values.close();formula.close()
