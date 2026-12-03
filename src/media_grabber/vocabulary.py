"""Reusable UTF-8 term files; model token budgets are checked in the worker."""
from pathlib import Path
from .media import MediaError

class Vocabulary:
    def __init__(self, settings):
        from .desktop_runtime import data_directory
        self.root=(settings.path.parent if settings else data_directory())/'词表'

    def listing(self):
        self.root.mkdir(parents=True,exist_ok=True)
        return {'root':str(self.root),'files':sorted(p.name for p in self.root.iterdir() if p.suffix.lower()=='.txt' and p.is_file() and not p.is_symlink())}

    def path(self,name):
        if not name or Path(name).name!=name or '/' in name or '\\' in name or not name.lower().endswith('.txt'):
            raise MediaError('ERR_VOCABULARY','词表需要是TXT文件。')
        target=self.root/name
        if target.is_symlink():raise MediaError('ERR_VOCABULARY','请选择词表文件夹中的普通TXT文件。')
        return target

    def import_text(self,name,text):
        target=self.path(name)
        if not text.strip() or '\ufffd' in text or '\x00' in text or len(text.encode('utf-8'))>65536:
            raise MediaError('ERR_VOCABULARY','请选择有效的UTF-8词表，大小不超过64 KB。')
        self.root.mkdir(parents=True,exist_ok=True)
        base=target.stem;number=1
        while True:
            try:
                with target.open('x',encoding='utf-8') as handle:handle.write(text.lstrip('\ufeff'))
                break
            except FileExistsError:
                number+=1;target=self.root/f'{base}-{number}.txt'
        return {'name':target.name,'path':str(target)}

    def import_file(self,path):
        source=Path(path).expanduser()
        if source.suffix.lower()!='.txt':raise MediaError('ERR_VOCABULARY','请选择TXT文件。')
        try:
            with source.open('rb') as handle:data=handle.read(65537)
            if len(data)>65536:raise ValueError('large')
            text=data.decode('utf-8-sig')
        except (OSError,ValueError):raise MediaError('ERR_VOCABULARY','请选择不超过64 KB的UTF-8 TXT。')
        return self.import_text(source.name,text)

    def read(self,name):
        if not name:return ''
        target=self.path(name)
        try:
            if target.stat().st_size>65536:raise ValueError('large')
            text=target.read_text(encoding='utf-8-sig')
            if not text.strip() or '\x00' in text:raise ValueError('empty')
            return text
        except (OSError,ValueError):raise MediaError('ERR_VOCABULARY','词表无法读取；请使用不超过64 KB的UTF-8 TXT。')
