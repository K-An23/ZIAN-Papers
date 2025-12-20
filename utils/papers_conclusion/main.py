'''
papers_conlusion 的 Docstring
给一个关键词，搜索论文数据库，返回包含该关键词的论文列表，并进行总结，并将总结信息保存到一个表格中
'''
from search_papers import *


rows = search_papers("D:/Workspace/self_tools/ZIAN_papers/db/iclr.db", ["jailbreak"], fields=["title", "abstract"])