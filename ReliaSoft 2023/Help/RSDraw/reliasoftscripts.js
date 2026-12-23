function rsGetTopicURL(){
       var str='';
       if(top.frames[1]!=null && top.frames[1].bsscright!=null){
              str=top.frames[1].bsscright.location.toString();
       } else{
              str=document.location.toString();
       }
       return str;
}

function requestAutotranslation(langId){
       var turl,url=rsGetTopicURL();
       if(url!=null&&url.length>0){
		switch (langId){
			case 'fr':
			case 'de':
			case 'es':
			case 'pt':
			case 'zh':
		              turl='http://translate.google.com/translate?sl=en&tl='+langId+'&u='+url
				window.open(turl,'_blank');
				break;
		}
       }
}
function rsBuildTopicURL(){
       var str,obj=document.getElementById('rstpcurl');
       if (obj!=null){
              str=''+rsGetTopicURL();

              obj.innerHTML=str;
       }
}


