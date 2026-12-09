// SPDX-License-Identifier: MIT
const queries = ["blender","qqq","zzx","krita","unity","maya","jazz","blender 캐릭터","ㅋㄹㅌ","ㅁㄷㄹ","zz","qt","xyz","zeta","ＦＩＲＥＦＯＸ","ㅂㄹ","ㄹㅑㄱㄷ래ㅌ","visual studio","텍스처","ㅋ","reder","brlender",""];
function apps(size) {
    return Array.from({length:size},(_,i)=>({id:"org.example."+i,
        name:["Blender","Krita","캐릭터 모델링","Unity","Maya","텍스처 편집","Firefox","Kate"][i%8]+" "+i,
        genericName:["3D creation","image drawing","render tool","코드 편집기"][i%4],
        keywords:["project","graphics","문서"],categories:[i%2?"Graphics":"Utility"]}));
}
function tasks() {
    return Array.from({length:100},(_,i)=>({id:i,text:
        ["blender 캐릭터 모델링","krita 스케치","렌더 검수","unity 씬","maya rigging","폴더 정리"][i%6]+" "+i+" "+"작업 기록 ".repeat(12)}));
}
function load(l,t) {
    const Launcher = new Function(l.replace(/^\.pragma library\s*/m,"")+
        "\nreturn {buildIndex,ranked,createRanker,textTier,initials,isInitialsQuery,searchLetterMask:typeof searchLetterMask==='function'?searchLetterMask:undefined};")();
    const Tasks = new Function("Launcher",t.replace(/^\.(pragma|import).*$/gm,"")+
        "\nreturn {buildTaskSearchIndex,searchIndexedTasks,searchTasks};")(Launcher);
    return {Launcher,Tasks};
}
module.exports={queries,apps,tasks,load};
