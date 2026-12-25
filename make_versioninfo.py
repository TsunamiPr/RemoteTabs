"""Sinh versioninfo.txt cho PyInstaller (--version-file) từ số phiên bản. Dùng: python make_versioninfo.py 1.2.3"""
import sys
v = sys.argv[1] if len(sys.argv) > 1 else "0.0.0"
nums = (v.split("-")[0].split(".") + ["0", "0", "0"])[:3]
t = tuple(int(x) if x.isdigit() else 0 for x in nums) + (0,)
open("versioninfo.txt", "w", encoding="utf-8").write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', ''),
      StringStruct('FileDescription', 'RemoteTabs - RDP/SSH/SFTP/FTP tabs'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'RemoteTabs'),
      StringStruct('OriginalFilename', 'RemoteTabs.exe'),
      StringStruct('ProductName', 'RemoteTabs'),
      StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""")
