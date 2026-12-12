// SPDX-License-Identifier: MIT
use super::*;

struct Home(PathBuf);
impl Drop for Home {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}
impl Home {
    fn new(name: &str) -> Self {
        let path = env::temp_dir().join(format!("mm-icons-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        Self(path)
    }
    fn file(&self, name: &str, text: &str) -> String {
        let path = self.0.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, text).unwrap();
        file_uri(&path)
    }
    fn data(&self) -> Vec<PathBuf> { vec![self.0.join("data")] }
    fn icons(&self) -> Icons { originals(&self.0, &self.data()) }
}

#[test]
fn the_best_application_picture_is_chosen_from_the_declared_folders() {
    let home = Home::new("rank");
    home.file("data/icons/hicolor/index.theme", "[Icon Theme]\nDirectories=16/apps,64/apps,s/apps,64/mime,../out\n\
        [16/apps]\nSize=16\n[64/apps]\nSize=64\nContext=Applications\n[s/apps]\nSize=48\nType=Scalable\n[64/mime]\nSize=64\nContext=MimeTypes\n[../out]\nSize=64\n");
    home.file("data/icons/hicolor/16/apps/small.png", "");
    let large = home.file("data/icons/hicolor/64/apps/small.png", "");
    home.file("data/icons/hicolor/64/apps/both.png", "");
    let vector = home.file("data/icons/hicolor/s/apps/both.svg", "");
    home.file("data/icons/hicolor/64/mime/type.png", "");
    home.file("data/icons/out/evil.png", "");
    let pixmap = home.file("data/pixmaps/한글.xpm", "");
    let icons = home.icons();
    assert_eq!(icons["small"], large);
    assert_eq!(icons["both"], vector);
    assert_eq!(icons["한글"], pixmap);
    assert!(!icons.contains_key("type") && !icons.contains_key("evil"));
}

#[test]
fn a_theme_without_an_index_uses_the_usual_folders() {
    let home = Home::new("plain");
    home.file("data/icons/hicolor/32x32/apps/app.png", "");
    let best = home.file("data/icons/hicolor/64x64/apps/app.png", "");
    home.file("data/icons/hicolor/symbolic/apps/app.svg", "");
    assert_eq!(home.icons()["app"], best);
}

#[test]
fn desktop_files_name_existing_pictures_by_path() {
    let home = Home::new("desktop");
    let picture = home.file("my app.png", "");
    let path = home.0.join("my app.png").into_os_string().into_string().unwrap();
    home.file("data/applications/a.desktop", &format!("[Desktop Entry]\nIcon={}\nIcon[ko]={picture}\n[Desktop Action x]\nIcon=/etc/passwd\n", path.replace(' ', "\\s")));
    home.file("data/applications/sub/b.desktop", "[Desktop Entry]\nIcon=/missing.png\n");
    let icons = home.icons();
    assert_eq!(icons.len(), 2);
    assert_eq!(icons[&path], picture);
    assert_eq!(icons[&picture], picture);
}

#[test]
fn a_pack_reads_its_parents_after_itself_and_hidden_ones_are_not_listed() {
    let home = Home::new("pack");
    let theme = |parents: &str| format!("[Icon Theme]\nInherits={parents}\nDirectories=a\n[a]\nSize=64\n");
    home.file(".icons/Child/index.theme", &theme("Parent,Child,hicolor"));
    let own = home.file(".icons/Child/a/one.png", "");
    home.file("data/icons/Parent/index.theme", &theme("Child"));
    home.file("data/icons/Parent/a/one.png", "");
    let inherited = home.file("data/icons/Parent/a/two.png", "");
    home.file("data/icons/Secret/index.theme", "[Icon Theme]\nHidden=true\nDirectories=a\n");
    home.file("data/icons/Broken/index.theme", "Directories=a\n");
    let roots = pack_roots(&home.0, &home.data());
    assert_eq!(packs(&roots), ["Child", "Parent"]);
    let Ok(Some(icons)) = pack(&roots, "Child") else { panic!() };
    assert_eq!(icons["one"], own);
    assert_eq!(icons["two"], inherited);
    for name in ["hicolor", "../Child", "Broken", "missing", ""] { assert!(matches!(pack(&roots, name), Ok(None)), "{name}"); }
}
