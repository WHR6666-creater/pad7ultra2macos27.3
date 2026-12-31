// SPDX-License-Identifier: MIT
//go:build (darwin && arm64) || (linux && meterfixture)

package main

import (
	"fmt"
	"github.com/ebitengine/purego"
)

func bindLibrary(path string, table map[string]any) error {
	handle, err := purego.Dlopen(path, purego.RTLD_LAZY|purego.RTLD_GLOBAL)
	if err != nil {
		return err
	}
	for name, ptr := range table {
		sym, err := purego.Dlsym(handle, name)
		if err != nil || sym == 0 {
			return fmt.Errorf("missing Darwin API %s", name)
		}
		purego.RegisterFunc(ptr, sym)
	}
	return nil
}
