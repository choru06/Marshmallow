// SPDX-License-Identifier: MIT
const titles=["한글 렌더링 모델링","캐릭터 텍스처 작업","Cafe\u0301 ＦＵＬＬ","작업 확인 ㄱㄹ"];
function items(){
    return Array.from({length:100},(_,i)=>({id:i,text:titles[i%4]+" "+i+" "+"프로젝트 작업 ".repeat(10)}));
}
const sequences={
    typing:["p","pr","pro","proj","proje","projec","project","project 1","project 10","project 100","프","프로","프로젝","프로젝트","프로젝트 ㅎ","프로젝트 ㅎㄱ","프로젝트 ㅎㄱ 렌","프로젝트 ㅎㄱ 렌더","프로젝트 ㅎㄱ 렌더링","없는","없는 단어","없는 단어 x"],
    unrelated:["ㅎㄱ","캐릭터","full café","작업","ㄱ","missing","렌더링","ㄱㄹ","프로젝트 ㅈㅇ","10","모델링","ㅋㄹㅌ"],
    repeated:["project","project","project","프로젝트","프로젝트","프로젝트"],
    broad:["프로","프로젝트","프로젝트 작업","프로젝트 작업 프로젝트","작업","작업 프로젝트"]
};
function benchmarkItems(){return items().map((x,i)=>({...x,text:x.text+" "+(i%13===0?"project render":"")}));}
module.exports={items,sequences,benchmarkItems};
