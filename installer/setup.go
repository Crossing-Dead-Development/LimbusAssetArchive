package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"syscall"
	"time"
	"unicode/utf16"
	"unsafe"
)

var user = syscall.NewLazyDLL("user32.dll")
var kernel = syscall.NewLazyDLL("kernel32.dll")
var endDialog = user.NewProc("EndDialog")
var selected int

func box(s string, flags uintptr) {
	a, _ := syscall.UTF16PtrFromString(s)
	b, _ := syscall.UTF16PtrFromString("Limbus Asset Archive 1.0.3")
	user.NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(a)), uintptr(unsafe.Pointer(b)), flags)
	runtime.KeepAlive(a)
	runtime.KeepAlive(b)
}
func word(b *[]byte, v uint16)  { *b = binary.LittleEndian.AppendUint16(*b, v) }
func dword(b *[]byte, v uint32) { *b = binary.LittleEndian.AppendUint32(*b, v) }
func str(b *[]byte, s string) {
	for _, c := range utf16.Encode([]rune(s)) {
		word(b, c)
	}
	word(b, 0)
}
func align(b *[]byte) {
	for len(*b)%4 != 0 {
		*b = append(*b, 0)
	}
}
func ctrl(b *[]byte, style uint32, x, y, w, h, id, cls uint16, caption string) {
	align(b)
	dword(b, style)
	dword(b, 0)
	for _, v := range []uint16{x, y, w, h, id, 0xffff, cls} {
		word(b, v)
	}
	str(b, caption)
	word(b, 0)
}

const languageComboID = 101
const cbAddString = 0x0143
const cbGetCurSel = 0x0147
const cbSetCurSel = 0x014e

var languageCodes = [...]int{1028, 2052, 1033}
var languageLabels = [...]string{"繁體中文", "简体中文", "English"}

func dialogProc(h, m, w, l uintptr) uintptr {
	switch m {
	case 0x110: // WM_INITDIALOG
		lc, _, _ := kernel.NewProc("GetUserDefaultUILanguage").Call()
		initial := 2
		switch lc {
		case 1028, 3076, 5124:
			initial = 0
		case 2052, 4100:
			initial = 1
		}
		send := user.NewProc("SendDlgItemMessageW")
		for i, label := range languageLabels {
			p, _ := syscall.UTF16PtrFromString(label)
			result, _, _ := send.Call(h, languageComboID, cbAddString, 0, uintptr(unsafe.Pointer(p)))
			runtime.KeepAlive(p)
			if result != uintptr(i) {
				endDialog.Call(h, ^uintptr(1))
				return 1
			}
		}
		result, _, _ := send.Call(h, languageComboID, cbSetCurSel, uintptr(initial), 0)
		if result != uintptr(initial) {
			endDialog.Call(h, ^uintptr(1))
			return 1
		}
		return 1
	case 0x111: // WM_COMMAND
		switch w & 0xffff {
		case 1:
			index, _, _ := user.NewProc("SendDlgItemMessageW").Call(h, languageComboID, cbGetCurSel, 0, 0)
			if index >= uintptr(len(languageCodes)) {
				return 1
			}
			selected = languageCodes[index]
			endDialog.Call(h, 1)
			return 1
		case 2:
			endDialog.Call(h, 0)
			return 1
		}
	case 0x10:
		endDialog.Call(h, 0)
		return 1
	}
	return 0
}
func choose() int {
	// Native modal Windows dialog; non-editable combo box (CBS_DROPDOWNLIST).
	// The combo height includes the expanded list, not the collapsed field.
	selected = 0
	b := make([]byte, 0, 512)
	dword(&b, 0x80c800c0|0x800)
	dword(&b, 0)
	word(&b, 4)
	for _, v := range []uint16{0, 0, 244, 104} {
		word(&b, v)
	}
	word(&b, 0)
	word(&b, 0)
	str(&b, "Limbus Asset Archive 1.0.3")
	word(&b, 9)
	str(&b, "Segoe UI")
	ctrl(&b, 0x50000000, 12, 10, 220, 27, 201, 0x82, "選擇安裝語言 / 选择安装语言\nSelect installation language")
	ctrl(&b, 0x50210003, 12, 40, 220, 66, languageComboID, 0x85, "")
	ctrl(&b, 0x50010001, 112, 77, 58, 15, 1, 0x80, "OK / 確定")
	ctrl(&b, 0x50010000, 176, 77, 56, 15, 2, 0x80, "Cancel")
	inst, _, _ := kernel.NewProc("GetModuleHandleW").Call(0)
	result, _, err := user.NewProc("DialogBoxIndirectParamW").Call(inst, uintptr(unsafe.Pointer(&b[0])), 0, syscall.NewCallback(dialogProc), 0)
	runtime.KeepAlive(b)
	if result == ^uintptr(0) {
		box(fmt.Sprint(err), 0x10)
		return 0
	}
	if result == ^uintptr(1) {
		box("Cannot initialize language selection / 無法初始化語言選單 / 无法初始化语言菜单", 0x10)
		return 0
	}
	if result != 1 {
		return 0
	}
	return selected
}

const productCode = "{848A53A0-ABF7-5224-9D9F-56C12E16CAD0}"
const cabName = "payload.cab"

var msiNames = map[int]string{1033: "LimbusAssetArchive-1.0.3-en-US-x64.msi", 1028: "LimbusAssetArchive-1.0.3-zh-TW-x64.msi", 2052: "LimbusAssetArchive-1.0.3-zh-CN-x64.msi"}

func hashFile(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err = io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}
func installed() bool {
	p, _ := syscall.UTF16PtrFromString(productCode)
	ret, _, _ := syscall.NewLazyDLL("msi.dll").NewProc("MsiQueryProductStateW").Call(uintptr(unsafe.Pointer(p)))
	runtime.KeepAlive(p)
	return int32(ret) == 5
}
func extract(entry *zip.File, root string) error {
	in, err := entry.Open()
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.CreateTemp(root, "installer-*.tmp")
	if err != nil {
		return err
	}
	tmp := out.Name()
	defer os.Remove(tmp)
	digest := sha256.New()
	n, copyErr := io.Copy(io.MultiWriter(out, digest), in)
	closeErr := out.Close()
	if copyErr != nil {
		return copyErr
	}
	if closeErr != nil {
		return closeErr
	}
	if uint64(n) != entry.UncompressedSize64 {
		return fmt.Errorf("Incomplete resource: %s", entry.Name)
	}
	path := filepath.Join(root, entry.Name)
	hash := hex.EncodeToString(digest.Sum(nil))
	if existing, e := hashFile(path); e == nil && existing == hash {
		return nil
	}
	return os.Rename(tmp, path)
}
func run() error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	maintenance := installed()
	lang := 1033
	if !maintenance {
		lang = choose()
		if lang == 0 {
			return nil
		}
	}
	local := os.Getenv("LOCALAPPDATA")
	if local == "" {
		return fmt.Errorf("LOCALAPPDATA unavailable")
	}
	root := filepath.Join(local, "CrossingDead", "InstallerCache", "1.0.3")
	if err := os.MkdirAll(root, 0700); err != nil {
		return err
	}
	var args []string
	if maintenance {
		args = []string{"/i", productCode}
	} else {
		exe, err := os.Executable()
		if err != nil {
			return err
		}
		z, err := zip.OpenReader(exe)
		if err != nil {
			return fmt.Errorf("Installer payload missing: %w", err)
		}
		defer z.Close()
		expected := map[string]bool{cabName: true}
		for _, name := range msiNames {
			expected[name] = true
		}
		entries := map[string]*zip.File{}
		for _, entry := range z.File {
			if !expected[entry.Name] || entries[entry.Name] != nil {
				return fmt.Errorf("Unexpected installer resource: %s", entry.Name)
			}
			entries[entry.Name] = entry
		}
		if len(entries) != len(expected) {
			return fmt.Errorf("Incomplete installer resources")
		}
		hash, err := hashFile(exe)
		if err != nil {
			return err
		}
		cache := filepath.Join(root, "shared-cab-"+hash)
		if err = os.MkdirAll(cache, 0700); err != nil {
			return err
		}
		name := msiNames[lang]
		// Both files stay in the same durable source folder for MSI repair.
		for _, n := range []string{cabName, name} {
			if err = extract(entries[n], cache); err != nil {
				return err
			}
		}
		args = []string{"/i", filepath.Join(cache, name)}
	}
	// Never pass TRANSFORMS. The chosen MSI already contains the localized UI.
	log := filepath.Join(root, "Install-"+time.Now().Format("20060102-150405.000")+".log")
	args = append(args, "/L*V", log)
	sysdir := os.Getenv("SystemRoot")
	if sysdir == "" {
		sysdir = `C:\Windows`
	}
	cmd := exec.Command(filepath.Join(sysdir, "System32", "msiexec.exe"), args...)
	err := cmd.Run()
	if e, ok := err.(*exec.ExitError); ok {
		switch e.ExitCode() {
		case 1602:
			return nil
		case 3010, 1641:
			box("Restart required / 需要重新啟動 / 需要重新启动", 0x40)
			return nil
		default:
			return fmt.Errorf("Windows Installer error %d\n安裝失敗 / 安装失败\nLog: %s", e.ExitCode(), log)
		}
	}
	if err != nil {
		return fmt.Errorf("%w\nLog: %s", err, log)
	}
	return nil
}
func main() {
	if err := run(); err != nil {
		box(err.Error(), 0x10)
		os.Exit(1)
	}
}
