package web

import (
	"bytes"
	"image/jpeg"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/craigderington/constella/explorer/internal/store"
)

func TestSocialCards(t *testing.T) {
	server := New(nil)
	handler := server.Routes()
	const origin = "https://explorer.catasterism.xyz"
	for _, tc := range []struct {
		template, title, path, image string
	}{
		{"overview", "Overview", "/", "/og-explorer.jpg"},
		{"observatory", "Observatory", "/observatory", "/og-observatory.jpg"},
	} {
		t.Run(tc.template, func(t *testing.T) {
			var html strings.Builder
			p := page{tc.title, &store.Stats{}, &overviewData{}, true}
			if err := server.pages[tc.template].ExecuteTemplate(&html, "layout", p); err != nil {
				t.Fatal(err)
			}
			for _, want := range []string{
				`property="og:url" content="` + origin + tc.path + `"`,
				`property="og:image" content="` + origin + tc.image + `"`,
				`name="twitter:image" content="` + origin + tc.image + `"`,
				`name="twitter:card" content="summary_large_image"`,
			} {
				if !strings.Contains(html.String(), want) {
					t.Errorf("missing %s", want)
				}
			}
			for _, method := range []string{"GET", "HEAD"} {
				w := httptest.NewRecorder()
				handler.ServeHTTP(w, httptest.NewRequest(method, tc.image, nil))
				if w.Code != 200 || w.Header().Get("Content-Type") != "image/jpeg" {
					t.Fatalf("%s image: %d %v", method, w.Code, w.Header())
				}
				if method == "GET" {
					size, err := jpeg.DecodeConfig(bytes.NewReader(w.Body.Bytes()))
					if err != nil || size.Width != 1200 || size.Height != 630 {
						t.Fatalf("unexpected JPEG: %v, %v", size, err)
					}
				}
			}
		})
	}
}
